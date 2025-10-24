
"""
EDI 835 Healthcare Claim Payment/Advice to CSV Converter 
Usage: python 835_parser_patched.py input.edi output.csv
"""

import csv
import sys
import logging
from datetime import datetime
from collections import defaultdict
from pathlib import Path

def parse_835_file(input_file, output_file):
    """Parse an 835 EDI file and convert it to CSV. Returns True if successful."""
    try:
        parser = EDI835Parser(input_file, output_file)
        parser.process_file()
        parser.write_csv()
        return True
    except Exception as e:
        print(f"Error parsing 835 file: {e}")
        return False

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class EDI835Parser:
    def __init__(self, input_file, output_file):
        self.input_file = input_file
        self.output_file = output_file
        self.current_claim = {}
        self.service_lines = []
        self.claims = []
        self.current_entity_type = ''
        self.current_loop_level = 'HEADER'  # HEADER, CLAIM, SERVICE
        self.provider_adjustments = []  # PLB
        self.errors = []
        self.line_number = 0

        # Delimiters (will be overridden by ISA detection)
        self.segment_term = '~'
        self.element_sep = '*'
        self.component_sep = ':'  # Common default for 005010

    # ---------- Utilities ----------

    
    def _detect_delimiters(self, raw: str):
        """
        Robust ISA delimiter detection per X12 005010:
        - Element separator = char right after 'ISA' (index of 'ISA' + 3)
        - Component element separator = value of ISA16 (a single char element)
        - Segment terminator = char immediately following ISA16
        """
        idx = raw.find('ISA')
        if idx == -1 or idx + 4 >= len(raw):
            logger.info("ISA segment not found; using defaults (~, *, :)")
            return  # keep defaults

        # Element separator is the character after 'ISA'
        elementSep = raw[idx + 3]
        self.element_sep = elementSep

        # Walk forward to find ISA16 (the 16th element after 'ISA')
        sep_count = 0
        pos = idx + 4  # start scanning after 'ISA' and the first element value
        # Count until we've seen 15 more separators (ISA01..ISA15 are before ISA16)
        while pos < len(raw) and sep_count < 15:
            if raw[pos] == elementSep:
                sep_count += 1
            pos += 1

        # Now pos is at the start of ISA16 (one-character component sep)
        if pos < len(raw):
            isa16_char = raw[pos]
            self.component_sep = isa16_char

            # Segment terminator should be the next character
            if pos + 1 < len(raw):
                seg_term_candidate = raw[pos + 1]
                # Basic sanity: prefer known terminators if candidate looks odd
                if seg_term_candidate.isalnum():
                    for cand in ['~', '\n', '\r', '\x1E']:
                        if cand in raw:
                            seg_term_candidate = cand if cand != '\n' and cand != '\r' else ''
                            if cand == '\r':
                                seg_term_candidate = '\r'
                            break
                self.segment_term = seg_term_candidate
            logger.info(f"Delimiters detected -> seg:'{self.segment_term}' elem:'{self.element_sep}' comp:'{self.component_sep}'")
        else:
            logger.info("Could not fully parse ISA; using defaults (~, *, :)")

    def parse_segment(self, segment):
        return segment.strip().split(self.element_sep)

    def parse_composite_element(self, element):
        if not element or self.component_sep not in element:
            return {'value': element}
        parts = element.split(self.component_sep)
        return {
            'qualifier': parts[0] if len(parts) > 0 else '',
            'value': parts[1] if len(parts) > 1 else '',
            'sub_elements': parts[2:] if len(parts) > 2 else []
        }

    def reset_claim(self):
        self.current_claim = defaultdict(str)
        self.service_lines = []
        self.current_loop_level = 'HEADER'

    def validate_elements(self, elements, min_required, segment_id):
        if len(elements) < min_required:
            error_msg = f"Line {self.line_number}: {segment_id} has {len(elements)} elements, needs {min_required}"
            logger.warning(error_msg)
            self.errors.append(error_msg)
            return False
        return True

    def parse_date(self, date_str, format_code=None):
        if not date_str:
            return ''
        date_str = date_str.strip()
        try:
            # Explicit format codes
            if format_code == 'D8' or (len(date_str) == 8 and date_str.isdigit()):
                return f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]}"
            if format_code == 'RD8' and '-' in date_str:
                a, b = date_str.split('-', 1)
                return f"{self.parse_date(a, 'D8')} to {self.parse_date(b, 'D8')}"
            if format_code == 'DT' and len(date_str) >= 12:
                return f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]} {date_str[8:10]}:{date_str[10:12]}"
            if format_code == 'TM':
                if len(date_str) == 4:
                    return f"{date_str[0:2]}:{date_str[2:4]}"
                if len(date_str) == 6:
                    return f"{date_str[0:2]}:{date_str[2:4]}:{date_str[4:6]}"
            # 6-digit YYMMDD
            if len(date_str) == 6 and date_str.isdigit():
                year = int(date_str[0:2])
                century = 2000 if year <= 50 else 1900
                return f"{century+year}-{date_str[2:4]}-{date_str[4:6]}"
        except Exception as e:
            logger.warning(f"Date parse error '{date_str}': {e}")
        return date_str

    def _to_float(self, v):
        try:
            return float(str(v).replace(',', ''))
        except Exception:
            return 0.0

    # ---------- Parsing ----------

    def process_file(self):
        with open(self.input_file, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        self._detect_delimiters(content)

        # Normalize and split into segments
        normalized = content.replace(self.segment_term + '\n', self.segment_term).replace(self.segment_term + '\r', self.segment_term)
        segments = [s for s in normalized.split(self.segment_term) if s.strip()]

        payment_info = {}
        payer_info = {}
        payee_info = {}

        for segment in segments:
            self.line_number += 1
            elements = self.parse_segment(segment)
            if not elements:
                continue
            segment_id = elements[0]

            if segment_id == 'ISA':
                self.process_isa_segment(elements)
            elif segment_id == 'GS':
                self.process_gs_segment(elements)
            elif segment_id == 'ST':
                self.process_st_segment(elements)
            elif segment_id == 'BPR':
                payment_info.update(self.process_bpr_segment(elements))
            elif segment_id == 'TRN':
                payment_info.update(self.process_trn_segment(elements))
            elif segment_id == 'REF':
                self.process_ref_segment(elements, payer_info)
            elif segment_id == 'DTM':
                self.process_dtm_segment(elements)
            elif segment_id == 'N1':
                entity_info = self.process_n1_segment(elements)
                if elements[1] == 'PR':
                    payer_info.update(entity_info)
                elif elements[1] == 'PE':
                    payee_info.update(entity_info)
            elif segment_id == 'N3':
                self.process_n3_segment(elements, payer_info, payee_info)
            elif segment_id == 'N4':
                self.process_n4_segment(elements, payer_info, payee_info)
            elif segment_id == 'PER':
                self.process_per_segment(elements, payer_info)
            elif segment_id == 'LX':
                self.current_loop_level = 'CLAIM'
            elif segment_id == 'TS3':
                self.process_ts3_segment(elements)
            elif segment_id == 'CLP':
                self.process_clp_segment(elements, payment_info, payer_info, payee_info)
            elif segment_id == 'NM1':
                self.process_nm1_segment(elements)
            elif segment_id == 'AMT':
                self.process_amt_segment(elements)
            elif segment_id == 'SVC':
                self.process_svc_segment(elements)
                self.current_loop_level = 'SERVICE'
            elif segment_id == 'CAS':
                self.process_cas_segment(elements)
            elif segment_id == 'LQ':
                self.process_lq_segment(elements)
            elif segment_id == 'PLB':
                self.process_plb_segment(elements)
            elif segment_id == 'MIA':
                self.process_mia_segment(elements)
            elif segment_id == 'MOA':
                self.process_moa_segment(elements)
            elif segment_id == 'QTY':
                self.process_qty_segment(elements)
            elif segment_id == 'TS2':
                self.process_ts2_segment(elements)
            elif segment_id == 'SE':
                if self.current_claim and self.current_claim.get('patient_control_number'):
                    self.save_current_claim()
                self.reset_claim()
                payment_info, payer_info, payee_info = {}, {}, {}
            elif segment_id == 'GE':
                self.process_ge_segment(elements)
            elif segment_id == 'IEA':
                self.process_iea_segment(elements)

    def process_st_segment(self, elements):
        if not self.validate_elements(elements, 3, 'ST'):
            return
        self.reset_claim()
        self.current_claim['transaction_type'] = '835'
        self.current_claim['transaction_control_number'] = elements[2] if len(elements) > 2 else ''

    def process_bpr_segment(self, elements):
        if not self.validate_elements(elements, 4, 'BPR'):
            return {}
        return {
            'transaction_handling_code': elements[1] if len(elements) > 1 else '',
            'total_payment_amount': elements[2] if len(elements) > 2 else '',
            'credit_or_debit_flag_code': elements[3] if len(elements) > 3 else '',
            'payment_method_type': elements[4] if len(elements) > 4 else '',
            'payment_format_code': elements[5] if len(elements) > 5 else '',
            'sender_bank_id_type': elements[6] if len(elements) > 6 else '',
            'sender_bank_id': elements[7] if len(elements) > 7 else '',
            'sender_account_type': elements[8] if len(elements) > 8 else '',
            'sender_bank_account_number': elements[9] if len(elements) > 9 else '',
            'payer_identifier': elements[10] if len(elements) > 10 else '',
            'originating_company_supplemental_code': elements[11] if len(elements) > 11 else '',
            'receiver_bank_id_type': elements[12] if len(elements) > 12 else '',
            'receiver_bank_id': elements[13] if len(elements) > 13 else '',
            'receiver_account_type': elements[14] if len(elements) > 14 else '',
            'receiver_account_number': elements[15] if len(elements) > 15 else '',
            'payment_date': self.parse_date(elements[16], 'D8') if len(elements) > 16 else ''
        }

    def process_trn_segment(self, elements):
        return {
            'trace_type_code': elements[1] if len(elements) > 1 else '',
            'check_or_eft_trace_number': elements[2] if len(elements) > 2 else '',
            'originating_company_id': elements[3] if len(elements) > 3 else '',
            'supplemental_trace_number': elements[4] if len(elements) > 4 else ''
        }

    def process_ref_segment(self, elements, payer_info=None):
        if len(elements) < 3:
            return
        ref_type = elements[1]
        ref_value = elements[2]
        ref_description = elements[3] if len(elements) > 3 else ''

        ref_mappings = {
            'EV': 'receiver_identification',
            'F2': 'version_identification',
            '1L': 'group_control_number',
            'CE': 'plan_coverage',
            '6R': 'line_control_number',
            'TJ': 'federal_tax_id',
            'PQ': 'payee_identification_number',
            'BLT': 'billing_type',
            'NF': 'national_provider_identifier',
            'G2': 'provider_commercial_number',
            'LU': 'location_number',
            'PZ': 'pharmacy_prescription_number',
            'BB': 'authorization_number',
            'G1': 'prior_authorization_number',
            'F8': 'original_reference_number',
            'BQ': 'health_insurance_policy_number',
            'HPI': 'health_insurance_rating_account_number',
            '2U': 'payer_identification_number',
            '0K': 'reconsideration_reason_code'
        }

        field_name = ref_mappings.get(ref_type)

        if field_name:
            if self.current_loop_level == 'SERVICE' and ref_type in ['6R', 'PZ'] and self.service_lines:
                target = self.service_lines[-1]
                prefix = 'line_'
            else:
                target = self.current_claim
                prefix = ''

            target[f'{prefix}{field_name}'] = ref_value
            if ref_description:
                target[f'{prefix}{field_name}_description'] = ref_description

            # Special case: payer EIN via PR loop + REF*TJ
            if self.current_entity_type == 'PR' and ref_type == 'TJ':
                self.current_claim['payer_ein'] = ref_value
                if payer_info is not None:
                    payer_info['payer_ein'] = ref_value
        else:
            self.current_claim[f'unknown_ref_{ref_type}'] = ref_value

    def process_dtm_segment(self, elements):
        if len(elements) < 3:
            return
        date_type = elements[1]
        raw2 = elements[2] if len(elements) > 2 else ''
        raw3 = elements[3] if len(elements) > 3 else ''
        if raw2 in ('D8', 'RD8', 'DT', 'TM'):
            date_format, date_value = raw2, raw3
        else:
            date_format, date_value = ('D8' if raw2 and raw2.isdigit() and len(raw2) in (6,8) else ''), raw2

        date_mappings = {
            '405': 'production_date',
            '232': 'service_date_from',
            '233': 'service_date_to',
            '472': 'service_date',
            '050': 'claim_received_date',
            '036': 'coverage_expiration_date',
            '434': 'statement_dates',
            '096': 'discharge_date',
            '435': 'admission_date',
        }

        field_name = date_mappings.get(date_type)
        parsed = self.parse_date(date_value, date_format)
        if not field_name:
            return

        if self.current_loop_level == 'SERVICE' and date_type in ['232', '233', '472'] and self.service_lines:
            target = self.service_lines[-1]
            prefix = 'line_'
        else:
            target = self.current_claim
            prefix = ''

        if date_type == '472':
            target[f'{prefix}service_date_from'] = parsed
            target[f'{prefix}service_date_to'] = parsed
        elif date_type == '434' and ' to ' in parsed:
            a, b = parsed.split(' to ', 1)
            self.current_claim['statement_date_from'] = a
            self.current_claim['statement_date_to'] = b
        else:
            target[f'{prefix}{field_name}'] = parsed

    def process_n1_segment(self, elements):
        # Map PR â†’ payer_*, PE â†’ payee_*
        entity_code = elements[1] if len(elements) > 1 else ''
        self.current_entity_type = entity_code
        name  = elements[2] if len(elements) > 2 else ''
        idtyp = elements[3] if len(elements) > 3 else ''
        ident = elements[4] if len(elements) > 4 else ''

        if entity_code == 'PR':
            return {
                'payer_name': name,
                'payer_identification_type': idtyp,
                'payer_identifier': ident
            }
        elif entity_code == 'PE':
            return {
                'payee_last_name_or_org_name': name,
                'payee_identification_type': idtyp,
                'payee_identifier': ident
            }
        else:
            # keep generic for any other entity we may want later
            return {
                f'{entity_code.lower()}_name': name,
                f'{entity_code.lower()}_identification_type': idtyp,
                f'{entity_code.lower()}_identifier': ident
            }

    def process_n3_segment(self, elements, payer_info, payee_info):
        if self.current_entity_type == 'PR':
            payer_info['payer_address_line'] = elements[1] if len(elements) > 1 else ''
            payer_info['payer_address_line2'] = elements[2] if len(elements) > 2 else ''
        elif self.current_entity_type == 'PE':
            payee_info['payee_address_line'] = elements[1] if len(elements) > 1 else ''
            payee_info['payee_address_line2'] = elements[2] if len(elements) > 2 else ''

    def process_n4_segment(self, elements, payer_info, payee_info):
        if self.current_entity_type == 'PR':
            payer_info['payer_address_city'] = elements[1] if len(elements) > 1 else ''
            payer_info['payer_address_state_code'] = elements[2] if len(elements) > 2 else ''
            payer_info['payer_address_zip_code'] = elements[3] if len(elements) > 3 else ''
        elif self.current_entity_type == 'PE':
            payee_info['payee_address_city'] = elements[1] if len(elements) > 1 else ''
            payee_info['payee_address_state_code'] = elements[2] if len(elements) > 2 else ''
            payee_info['payee_address_zip_code'] = elements[3] if len(elements) > 3 else ''

    def process_per_segment(self, elements, payer_info):
        if len(elements) < 3:
            return
        contact_name = elements[2]
        qualifier = elements[1]
        if self.current_entity_type == 'PR':
            if qualifier == 'BL':
                self.current_claim['payer_billing_contact_name'] = contact_name
            elif qualifier == 'IC':
                self.current_claim['payer_information_contact_name'] = contact_name
            else:
                if not payer_info.get('payer_contact1_name'):
                    payer_info['payer_contact1_name'] = contact_name
                    contact_idx, contact_num = 3, 1
                    while contact_idx < len(elements) - 1 and contact_num <= 3:
                        ctype = elements[contact_idx]
                        cval = elements[contact_idx + 1] if contact_idx + 1 < len(elements) else ''
                        if ctype and cval:
                            payer_info[f'payer_contact1_contact_number{contact_num}_type'] = ctype
                            payer_info[f'payer_contact1_contact_number{contact_num}_number'] = cval
                            contact_num += 1
                        contact_idx += 2
                else:
                    payer_info['payer_contact2_name'] = contact_name
        elif qualifier == 'CX':
            self.current_claim['claims_contact_name'] = contact_name
            if len(elements) > 4:
                self.current_claim['claims_contact_type'] = elements[3]
                self.current_claim['claims_contact_number'] = elements[4]

    def process_ts3_segment(self, elements):
        if len(elements) < 2:
            return
        self.current_claim.update({
            'provider_summary_id': elements[1] if len(elements) > 1 else '',
            'facility_type_code': elements[2] if len(elements) > 2 else '',
            'fiscal_period_date': self.parse_date(elements[3], 'D8') if len(elements) > 3 else '',
            'total_claim_count': elements[4] if len(elements) > 4 else '',
            'total_claim_charge_amount': elements[5] if len(elements) > 5 else '',
            'total_covered_charge_amount': elements[6] if len(elements) > 6 else '',
            'total_noncovered_charge_amount': elements[7] if len(elements) > 7 else '',
            'total_denied_charge_amount': elements[8] if len(elements) > 8 else '',
            'total_provider_payment_amount': elements[9] if len(elements) > 9 else '',
            'total_approved_amount': elements[10] if len(elements) > 10 else '',
            'total_allowed_amount': elements[11] if len(elements) > 11 else '',
            'total_medicare_amount': elements[12] if len(elements) > 12 else '',
            'total_patient_responsibility_amount': elements[13] if len(elements) > 13 else '',
            'total_patient_payment_amount': elements[14] if len(elements) > 14 else '',
            'total_adjustment_amount': elements[15] if len(elements) > 15 else '',
            'total_grievance_amount': elements[16] if len(elements) > 16 else '',
            'total_appeal_amount': elements[17] if len(elements) > 17 else '',
            'adjustment_indicator': elements[18] if len(elements) > 18 else ''
        })

    def process_clp_segment(self, elements, payment_info, payer_info, payee_info):
        if not self.validate_elements(elements, 7, 'CLP'):
            return

        if self.current_claim and self.current_claim.get('patient_control_number'):
            self.save_current_claim()

        self.reset_claim()
        self.current_loop_level = 'CLAIM'

        for d in (payment_info, payer_info, payee_info):
            for k, v in d.items():
                self.current_claim[k] = v

        self.current_claim['patient_control_number'] = elements[1]
        self.current_claim['claim_status'] = elements[2]
        self.current_claim['charge_amount'] = elements[3]
        self.current_claim['payment_amount'] = elements[4]
        self.current_claim['patient_responsibility_amount'] = elements[5] if len(elements) > 5 else ''
        self.current_claim['claim_filing_indicator_code'] = elements[6] if len(elements) > 6 else ''
        self.current_claim['payer_control_number'] = elements[7] if len(elements) > 7 else ''
        self.current_claim['facility_code'] = elements[8] if len(elements) > 8 else ''
        self.current_claim['frequency_type_code'] = elements[9] if len(elements) > 9 else ''

        if len(elements) > 10:
            drg = self.parse_composite_element(elements[10])
            self.current_claim['drg_code'] = drg.get('qualifier', '')
            self.current_claim['drg_weight'] = drg.get('value', '')
            if drg.get('sub_elements'):
                self.current_claim['discharge_fraction'] = drg['sub_elements'][0]

        # Derive submission type (837I vs 837P) based on available indicators
        self._derive_submission_type()

    # Common NM1 extraction with NPI convenience
    def _extract_nm1_fields(self, elements, target, prefix):
        idtyp = elements[8] if len(elements) > 8 else ''
        ident = elements[9] if len(elements) > 9 else ''
        target.update({
            f'{prefix}_entity_type': elements[2] if len(elements) > 2 else '',
            f'{prefix}_last_name': elements[3] if len(elements) > 3 else '',
            f'{prefix}_first_name': elements[4] if len(elements) > 4 else '',
            f'{prefix}_middle_name': elements[5] if len(elements) > 5 else '',
            f'{prefix}_name_prefix': elements[6] if len(elements) > 6 else '',
            f'{prefix}_name_suffix': elements[7] if len(elements) > 7 else '',
            f'{prefix}_identification_type': idtyp,
            f'{prefix}_identifier': ident,
            f'{prefix}_entity_relationship_code': elements[10] if len(elements) > 10 else '',
            f'{prefix}_entity_identifier_code': elements[11] if len(elements) > 11 else ''
        })
        if idtyp == 'XX' and ident:
            target[f'{prefix}_npi'] = ident

    def process_nm1_segment(self, elements):
        if not self.validate_elements(elements, 4, 'NM1'):
            return
        entity_code = elements[1]

        def _target_and_prefix(line_prefix, claim_prefix):
            if self.current_loop_level == 'SERVICE' and self.service_lines:
                return self.service_lines[-1], line_prefix
            return self.current_claim, claim_prefix

        mapping = {
            'QC': (self.current_claim, 'patient'),
            'IL': (self.current_claim, 'subscriber'),
            'QD': (self.current_claim, 'corrected_patient'),
            '82': _target_and_prefix('line_rendering_provider', 'rendering_provider'),
            '85': _target_and_prefix('line_billing_provider', 'billing_provider'),
            '87': (self.current_claim, 'pay_to_provider'),
            'QB': _target_and_prefix('line_coordinated_care_provider', 'coordinated_care_provider'),
            'DN': (self.current_claim, 'referring_provider'),
            'P3': (self.current_claim, 'primary_care_provider'),
            'TT': (self.current_claim, 'crossover_carrier'),
            'PR': (self.current_claim, 'corrected_payer'),
            '71': (self.current_claim, 'attending_physician'),
            '72': (self.current_claim, 'operating_physician'),
            '74': (self.current_claim, 'corrected_priority_payer'),
            'GB': (self.current_claim, 'primary_care_physician'),
        }

        if entity_code in ['82', '85', 'QB']:
            target, prefix = mapping[entity_code]
        else:
            target, prefix = mapping.get(entity_code, (self.current_claim, f'unknown_entity_{entity_code}'))
        # Safety: ensure target is a dict-like mapping
        if not isinstance(target, dict):
            target = self.current_claim
        self._extract_nm1_fields(elements, target, prefix)

    def process_amt_segment(self, elements):
        if len(elements) < 3:
            return
        amount_type = elements[1]
        amount_value = elements[2]

        amount_mappings = {
            'AU': 'coverage_amount',
            'B6': 'allowed_amount',
            'KH': 'other_subscriber_amount',
            'T': 'total_actual_adjudicated_amount',
            'T2': 'total_submitted_amount',
            'A8': 'non_covered_charge_amount',
            'D': 'discount_amount',
            'E': 'per_diem_limit_amount',
            'F5': 'patient_paid_amount',
            'I': 'interest_amount',
            'T3': 'total_approved_amount'
        }

        field_name = amount_mappings.get(amount_type)
        if field_name:
            if self.current_loop_level == 'SERVICE' and amount_type in ['B6'] and self.service_lines:
                target = self.service_lines[-1]
                prefix = 'line_'
            else:
                target = self.current_claim
                prefix = ''
            target[f'{prefix}{field_name}'] = amount_value
        else:
            for i in range(1, 6):
                if not self.current_claim.get(f'supplemental_amt{i}_type'):
                    self.current_claim[f'supplemental_amt{i}_type'] = amount_type
                    self.current_claim[f'supplemental_amt{i}_amount'] = amount_value
                    break

    def process_svc_segment(self, elements):
        if not self.validate_elements(elements, 3, 'SVC'):
            return
        service_line = {}
        if len(elements) > 1 and elements[1]:
            svc = self.parse_composite_element(elements[1])
            service_line['line_procedure_code_type'] = svc.get('qualifier', '')
            service_line['line_procedure_code'] = svc.get('value', '')
            subs = svc.get('sub_elements', [])
            for i, mod in enumerate(subs[:4], 1):
                service_line[f'line_procedure_modifier{i}_code'] = mod
            if len(subs) > 4:
                service_line['line_revenue_code'] = subs[-1]

        service_line['line_charge_amount'] = elements[2] if len(elements) > 2 else ''
        service_line['line_paid_amount'] = elements[3] if len(elements) > 3 else ''
        service_line['line_revenue_code'] = elements[4] if len(elements) > 4 else ''  # Override if present
        service_line['line_unit_count'] = elements[5] if len(elements) > 5 else ''

        if len(elements) > 6 and elements[6]:
            orig = self.parse_composite_element(elements[6])
            service_line['line_original_procedure_code'] = orig.get('value', '')
            subs = orig.get('sub_elements', [])
            for i, mod in enumerate(subs[:4], 1):
                service_line[f'line_original_procedure_modifier{i}_code'] = mod
            if len(subs) > 4:
                service_line['line_original_revenue_code'] = subs[-1]

        service_line['line_original_unit_count'] = elements[7] if len(elements) > 7 else ''
        service_line['line_quantity'] = elements[8] if len(elements) > 8 else ''
        service_line['line_control_number'] = elements[9] if len(elements) > 9 else ''
        self.service_lines.append(service_line)

    def process_cas_segment(self, elements):
        if len(elements) < 4:
            return
        adj_group = elements[1]

        if self.current_loop_level == 'SERVICE' and self.service_lines:
            target = self.service_lines[-1]
            prefix = 'line_adj'
        else:
            target = self.current_claim
            prefix = 'adj'

        adj_num = 1
        while adj_num <= 6 and target.get(f'{prefix}{adj_num}_reason_code'):
            adj_num += 1

        adj_idx = 2
        while adj_idx < len(elements) - 1 and adj_num <= 6:
            reason = elements[adj_idx]
            amount = elements[adj_idx + 1] if adj_idx + 1 < len(elements) else ''
            quantity = elements[adj_idx + 2] if adj_idx + 2 < len(elements) else ''

            if reason:
                target[f'{prefix}{adj_num}_group'] = adj_group
                target[f'{prefix}{adj_num}_reason_code'] = reason
                target[f'{prefix}{adj_num}_amount'] = amount
                target[f'{prefix}{adj_num}_quantity'] = quantity
                adj_num += 1
            adj_idx += 3

    def process_lq_segment(self, elements):
        if len(elements) < 3:
            return
        remark_qualifier = elements[1]
        remark_code = elements[2]

        if self.current_loop_level == 'SERVICE' and self.service_lines:
            target = self.service_lines[-1]
            prefix = 'line_remark_code'
        else:
            target = self.current_claim
            prefix = 'remark_code'

        for i in range(1, 6):
            if not target.get(f'{prefix}{i}'):
                target[f'{prefix}{i}'] = remark_code
                target[f'{prefix}{i}_qualifier'] = remark_qualifier
                break

    def process_plb_segment(self, elements):
        if len(elements) < 4:
            return
        plb_record = {
            'provider_identifier': elements[1],
            'fiscal_period_date': self.parse_date(elements[2], 'D8'),
            'adjustments': []
        }
        idx = 3
        while idx < len(elements) - 1:
            comp = self.parse_composite_element(elements[idx]) if idx < len(elements) else {}
            amt = elements[idx + 1] if idx + 1 < len(elements) else ''
            if comp.get('value') and amt:
                plb_record['adjustments'].append({
                    'qualifier': comp.get('qualifier', ''),
                    'identifier': comp.get('value', ''),
                    'amount': amt
                })
            idx += 2
        self.provider_adjustments.append(plb_record)
        if plb_record['adjustments']:
            total = sum(self._to_float(a['amount']) for a in plb_record['adjustments'])
            self.current_claim['provider_level_adjustment_total'] = f"{total:.2f}"
            self.current_claim['provider_level_adjustment_count'] = str(len(plb_record['adjustments']))

    def process_mia_segment(self, elements):
        if len(elements) < 2:
            return
        fields = {
            'mia_covered_days_count': elements[1] if len(elements) > 1 else '',
            'mia_pps_operating_outlier_amount': elements[2] if len(elements) > 2 else '',
            'mia_lifetime_psychiatric_days_count': elements[3] if len(elements) > 3 else '',
            'mia_drg_amount': elements[4] if len(elements) > 4 else '',
            'mia_remark_code': elements[5] if len(elements) > 5 else '',
            'mia_disproportionate_share_amount': elements[6] if len(elements) > 6 else '',
            'mia_msp_pass_through_amount': elements[7] if len(elements) > 7 else '',
            'mia_pps_capital_amount': elements[8] if len(elements) > 8 else '',
            'mia_cost_report_day_count': elements[15] if len(elements) > 15 else ''
        }
        self.current_claim.update(fields)

    def process_moa_segment(self, elements):
        if len(elements) < 2:
            return
        fields = {
            'moa_reimbursement_rate': elements[1] if len(elements) > 1 else '',
            'moa_hcpcs_payable_amount': elements[2] if len(elements) > 2 else '',
            'moa_remark_code': elements[3] if len(elements) > 3 else '',
            'moa_end_stage_renal_disease_payment_amount': elements[4] if len(elements) > 4 else '',
            'moa_nonpayable_professional_component_amount': elements[5] if len(elements) > 5 else ''
        }
        self.current_claim.update(fields)

    def process_qty_segment(self, elements):
        if len(elements) < 3:
            return
        qual, amt = elements[1], elements[2]
        mapping = {
            'CA': 'covered_actual',
            'CD': 'covered_days',
            'LA': 'lifetime_reserve_actual',
            'LE': 'lifetime_reserve_estimated',
            'NA': 'non_covered_actual',
            'NE': 'non_covered_estimated',
            'NR': 'not_replaced_blood_units',
            'OU': 'outlier_days',
            'PS': 'prescription',
            'VS': 'visits'
        }
        field = mapping.get(qual)
        if self.current_loop_level == 'SERVICE' and self.service_lines:
            target = self.service_lines[-1]
            prefix = 'line_'
        else:
            target = self.current_claim
            prefix = ''
        
        if field:
            target[f'{prefix}qty_{field}'] = amt
        else:
            target[f'unknown_qty_{qual}'] = amt

    def process_isa_segment(self, elements):
        if not self.validate_elements(elements, 16, 'ISA'):
            return
        self.current_claim.update({
            'isa_authorization_qualifier': elements[1] if len(elements) > 1 else '',
            'isa_authorization_info': elements[2] if len(elements) > 2 else '',
            'isa_security_qualifier': elements[3] if len(elements) > 3 else '',
            'isa_security_info': elements[4] if len(elements) > 4 else '',
            'isa_sender_qualifier': elements[5] if len(elements) > 5 else '',
            'isa_sender_id': elements[6] if len(elements) > 6 else '',
            'isa_receiver_qualifier': elements[7] if len(elements) > 7 else '',
            'isa_receiver_id': elements[8] if len(elements) > 8 else '',
            'isa_date': self.parse_date(elements[9], 'D6') if len(elements) > 9 else '',
            'isa_time': elements[10] if len(elements) > 10 else '',
            'isa_repetition_sep': elements[11] if len(elements) > 11 else '',
            'isa_version': elements[12] if len(elements) > 12 else '',
            'isa_control_number': elements[13] if len(elements) > 13 else '',
            'isa_ack_requested': elements[14] if len(elements) > 14 else '',
            'isa_usage_indicator': elements[15] if len(elements) > 15 else '',
            'isa_component_sep': elements[16] if len(elements) > 16 else ''
        })

    def process_gs_segment(self, elements):
        if not self.validate_elements(elements, 8, 'GS'):
            return
        self.current_claim.update({
            'gs_functional_id': elements[1] if len(elements) > 1 else '',
            'gs_sender_code': elements[2] if len(elements) > 2 else '',
            'gs_receiver_code': elements[3] if len(elements) > 3 else '',
            'gs_date': self.parse_date(elements[4], 'D8') if len(elements) > 4 else '',
            'gs_time': elements[5] if len(elements) > 5 else '',
            'gs_group_control': elements[6] if len(elements) > 6 else '',
            'gs_responsible_agency': elements[7] if len(elements) > 7 else '',
            'gs_version': elements[8] if len(elements) > 8 else ''
        })

    def process_ts2_segment(self, elements):
        if len(elements) < 2:
            return
        self.current_claim.update({
            'ts2_provider_summary_id': elements[1] if len(elements) > 1 else '',
            'ts2_facility_type_code': elements[2] if len(elements) > 2 else '',
            'ts2_fiscal_period_date': self.parse_date(elements[3], 'D8') if len(elements) > 3 else '',
            'ts2_total_claim_count': elements[4] if len(elements) > 4 else '',
            'ts2_total_claim_charge_amount': elements[5] if len(elements) > 5 else '',
            'ts2_total_covered_charge_amount': elements[6] if len(elements) > 6 else '',
            'ts2_total_noncovered_charge_amount': elements[7] if len(elements) > 7 else '',
            'ts2_total_denied_charge_amount': elements[8] if len(elements) > 8 else '',
            'ts2_total_provider_payment_amount': elements[9] if len(elements) > 9 else '',
            'ts2_total_approved_amount': elements[10] if len(elements) > 10 else '',
            'ts2_total_allowed_amount': elements[11] if len(elements) > 11 else '',
            'ts2_total_medicare_amount': elements[12] if len(elements) > 12 else '',
            'ts2_total_patient_responsibility_amount': elements[13] if len(elements) > 13 else '',
            'ts2_total_patient_payment_amount': elements[14] if len(elements) > 14 else '',
            'ts2_total_adjustment_amount': elements[15] if len(elements) > 15 else '',
            'ts2_total_grievance_amount': elements[16] if len(elements) > 16 else '',
            'ts2_total_appeal_amount': elements[17] if len(elements) > 17 else '',
            'ts2_adjustment_indicator': elements[18] if len(elements) > 18 else ''
        })

    def process_ge_segment(self, elements):
        """Process GE (Functional Group Trailer) segment"""
        if not self.validate_elements(elements, 3, 'GE'):
            return
        self.current_claim.update({
            'ge_transaction_set_count': elements[1] if len(elements) > 1 else '',
            'ge_group_control_number': elements[2] if len(elements) > 2 else ''
        })

    def process_iea_segment(self, elements):
        """Process IEA (Interchange Control Trailer) segment"""
        if not self.validate_elements(elements, 3, 'IEA'):
            return
        self.current_claim.update({
            'iea_functional_group_count': elements[1] if len(elements) > 1 else '',
            'iea_interchange_control_number': elements[2] if len(elements) > 2 else ''
        })

    def save_current_claim(self):
        self.current_claim['id'] = f"ERA_{len(self.claims) + 1:06d}"
        self.current_claim['file_name'] = Path(self.input_file).name
        self._calculate_claim_totals()
        if self.service_lines:
            for i, line in enumerate(self.service_lines, 1):
                row = self.current_claim.copy()
                row['service_line_number'] = str(i)
                row.update(line)
                self.claims.append(row)
        else:
            self.current_claim['service_line_number'] = '0'
            self.claims.append(self.current_claim)

    def _derive_submission_type(self):
        """
        Attempt to derive whether the claim was originally submitted as 837I (Institutional)
        or 837P (Professional) based on available indicators in the 835 data.
        This is an inference, not definitive, as the 835 doesn't explicitly contain this info.
        """
        filing_indicator = self.current_claim.get('claim_filing_indicator_code', '')
        facility_code = self.current_claim.get('facility_code', '')
        frequency_code = self.current_claim.get('frequency_type_code', '')
        drg_code = self.current_claim.get('drg_code', '')

        inst_score = 0
        prof_score = 0

        # Strong institutional indicators
        if filing_indicator == 'MA':  # Medicare Part A
            inst_score += 2
        if facility_code and facility_code in ['11', '12', '13', '14', '15', '16', '17', '18', '19', '20', '21', '22', '23', '24', '25', '26', '31', '32', '33', '34', '41', '42', '43', '44', '45', '46', '47', '49', '50', '51', '52', '53', '54', '55', '56', '57', '58', '59', '60', '61', '62', '63', '64', '65', '66', '67', '68', '69', '70', '71', '72', '80', '81', '82', '83', '84', '85', '86', '87', '88', '89', '90', '91', '92', '93', '94', '95', '96', '97', '98', '99']:  # Facility type codes
            inst_score += 2
        if drg_code:  # DRG codes are institutional
            inst_score += 2
        if self.current_claim.get('mia_covered_days_count'):  # MIA segment (Medicare Inpatient)
            inst_score += 2
        if self.current_claim.get('provider_summary_id'):  # TS3 segment
            inst_score += 1

        # Strong professional indicators
        if filing_indicator == 'MB':  # Medicare Part B
            prof_score += 2
        if self.current_claim.get('moa_reimbursement_rate'):  # MOA segment (Medicare Outpatient)
            prof_score += 2
        if self.current_claim.get('ts2_provider_summary_id'):  # TS2 segment
            prof_score += 1

        # Check service lines for additional indicators
        has_revenue_codes = False
        has_cpt_codes = False
        for line in self.service_lines:
            if line.get('line_revenue_code'):
                has_revenue_codes = True
            if line.get('line_procedure_code_type') in ['HC', 'HP', 'UC']:
                has_cpt_codes = True

        if has_revenue_codes:
            inst_score += 1
        if has_cpt_codes:
            prof_score += 1

        # Make determination
        if inst_score > prof_score:
            self.current_claim['derived_submission_type'] = '837I'
            self.current_claim['derived_submission_confidence'] = 'High' if inst_score >= 3 else 'Medium'
        elif prof_score > inst_score:
            self.current_claim['derived_submission_type'] = '837P'
            self.current_claim['derived_submission_confidence'] = 'High' if prof_score >= 3 else 'Medium'
        else:
            self.current_claim['derived_submission_type'] = 'Unknown'
            self.current_claim['derived_submission_confidence'] = 'Low'

    def _calculate_claim_totals(self):
        if not self.service_lines:
            return
        total_chg = total_pay = total_adj = 0.0
        for line in self.service_lines:
            total_chg += self._to_float(line.get('line_charge_amount', 0))
            total_pay += self._to_float(line.get('line_paid_amount', 0))
            for i in range(1, 7):
                total_adj += abs(self._to_float(line.get(f'line_adj{i}_amount', 0)))
        self.current_claim['calculated_total_line_charges'] = f"{total_chg:.2f}"
        self.current_claim['calculated_total_line_payments'] = f"{total_pay:.2f}"
        self.current_claim['calculated_total_line_adjustments'] = f"{total_adj:.2f}"

    def write_csv(self):
        fieldnames = [
            # === RECORD IDENTIFICATION ===
            'id', 'file_name', 'transaction_type', 'service_line_number',
            
            # === INTERCHANGE CONTROL (ISA) ===
            'isa_authorization_qualifier', 'isa_authorization_info', 'isa_security_qualifier', 'isa_security_info',
            'isa_sender_qualifier', 'isa_sender_id', 'isa_receiver_qualifier', 'isa_receiver_id',
            'isa_date', 'isa_time', 'isa_repetition_sep', 'isa_version', 'isa_control_number',
            'isa_ack_requested', 'isa_usage_indicator', 'isa_component_sep',

            # === FUNCTIONAL GROUP (GS/GE) ===
            'gs_functional_id', 'gs_sender_code', 'gs_receiver_code', 'gs_date', 'gs_time',
            'gs_group_control', 'gs_responsible_agency', 'gs_version',
            'ge_transaction_set_count', 'ge_group_control_number',
            
            # === TRANSACTION SET CONTROL (ST/SE) ===
            'transaction_control_number',
            
            # === INTERCHANGE TRAILER (IEA) ===
            'iea_functional_group_count', 'iea_interchange_control_number',

            # === PAYMENT INFORMATION (BPR/TRN) ===
            'transaction_handling_code', 'total_payment_amount', 'credit_or_debit_flag_code', 'payment_method_type',
            'payment_format_code', 'sender_bank_id_type', 'sender_bank_id', 'sender_account_type',
            'sender_bank_account_number', 'payer_identifier', 'originating_company_supplemental_code',
            'receiver_bank_id_type', 'receiver_bank_id', 'receiver_account_type', 'receiver_account_number',
            'payment_date', 'trace_type_code', 'check_or_eft_trace_number', 'originating_company_id',
            'supplemental_trace_number',

            # === PAYER INFORMATION ===
            'payer_name', 'payer_identification_type', 'payer_identifier', 'payer_ein',
            'payer_address_line', 'payer_address_line2', 'payer_address_city',
            'payer_address_state_code', 'payer_address_zip_code',
            'payer_contact1_name', 'payer_contact1_contact_number1_type', 'payer_contact1_contact_number1_number',
            'payer_contact1_contact_number2_type', 'payer_contact1_contact_number2_number',
            'payer_contact1_contact_number3_type', 'payer_contact1_contact_number3_number',
            'payer_contact2_name', 'payer_billing_contact_name', 'payer_information_contact_name',

            # === PAYEE INFORMATION ===
            'payee_last_name_or_org_name', 'payee_identification_type', 'payee_identifier',
            'payee_address_line', 'payee_address_line2', 'payee_address_city',
            'payee_address_state_code', 'payee_address_zip_code',

            # === CLAIM BASIC INFORMATION ===
            'patient_control_number', 'claim_status', 'charge_amount', 'payment_amount',
            'patient_responsibility_amount', 'claim_filing_indicator_code', 'payer_control_number',
            'facility_code', 'frequency_type_code', 'derived_submission_type', 'derived_submission_confidence',

            # === DRG INFORMATION ===
            'drg_code', 'drg_weight', 'discharge_fraction',

            # === PATIENT/SUBSCRIBER INFORMATION ===
            'patient_entity_type', 'patient_last_name', 'patient_first_name', 'patient_middle_name',
            'patient_name_prefix', 'patient_name_suffix', 'patient_identification_type', 'patient_identifier',
            'patient_entity_relationship_code', 'patient_entity_identifier_code',
            'subscriber_entity_type', 'subscriber_last_name', 'subscriber_first_name', 'subscriber_middle_name',
            'subscriber_name_prefix', 'subscriber_name_suffix', 'subscriber_identification_type', 'subscriber_identifier',
            'subscriber_entity_relationship_code', 'subscriber_entity_identifier_code',
            'corrected_patient_entity_type', 'corrected_patient_last_name', 'corrected_patient_first_name', 'corrected_patient_middle_name',
            'corrected_patient_name_prefix', 'corrected_patient_name_suffix', 'corrected_patient_identification_type', 'corrected_patient_identifier',
            'corrected_patient_entity_relationship_code', 'corrected_patient_entity_identifier_code',

            # === PROVIDER INFORMATION (CLAIM LEVEL) ===
            'rendering_provider_entity_type', 'rendering_provider_last_name', 'rendering_provider_first_name', 'rendering_provider_middle_name',
            'rendering_provider_name_prefix', 'rendering_provider_name_suffix', 'rendering_provider_identification_type', 'rendering_provider_identifier', 'rendering_provider_npi',
            'rendering_provider_entity_relationship_code', 'rendering_provider_entity_identifier_code',
            
            'billing_provider_entity_type', 'billing_provider_last_name', 'billing_provider_first_name', 'billing_provider_middle_name',
            'billing_provider_name_prefix', 'billing_provider_name_suffix', 'billing_provider_identification_type', 'billing_provider_identifier', 'billing_provider_npi',
            'billing_provider_entity_relationship_code', 'billing_provider_entity_identifier_code',
            
            'pay_to_provider_entity_type', 'pay_to_provider_last_name', 'pay_to_provider_first_name', 'pay_to_provider_middle_name',
            'pay_to_provider_name_prefix', 'pay_to_provider_name_suffix', 'pay_to_provider_identification_type', 'pay_to_provider_identifier', 'pay_to_provider_npi',
            'pay_to_provider_entity_relationship_code', 'pay_to_provider_entity_identifier_code',
            
            'referring_provider_entity_type', 'referring_provider_last_name', 'referring_provider_first_name', 'referring_provider_middle_name',
            'referring_provider_name_prefix', 'referring_provider_name_suffix', 'referring_provider_identification_type', 'referring_provider_identifier', 'referring_provider_npi',
            'referring_provider_entity_relationship_code', 'referring_provider_entity_identifier_code',
            
            'primary_care_provider_entity_type', 'primary_care_provider_last_name', 'primary_care_provider_first_name', 'primary_care_provider_middle_name',
            'primary_care_provider_name_prefix', 'primary_care_provider_name_suffix', 'primary_care_provider_identification_type', 'primary_care_provider_identifier', 'primary_care_provider_npi',
            'primary_care_provider_entity_relationship_code', 'primary_care_provider_entity_identifier_code',
            
            'coordinated_care_provider_entity_type', 'coordinated_care_provider_last_name', 'coordinated_care_provider_first_name', 'coordinated_care_provider_middle_name',
            'coordinated_care_provider_name_prefix', 'coordinated_care_provider_name_suffix', 'coordinated_care_provider_identification_type', 'coordinated_care_provider_identifier', 'coordinated_care_provider_npi',
            'coordinated_care_provider_entity_relationship_code', 'coordinated_care_provider_entity_identifier_code',
            
            'attending_physician_entity_type', 'attending_physician_last_name', 'attending_physician_first_name', 'attending_physician_middle_name',
            'attending_physician_name_prefix', 'attending_physician_name_suffix', 'attending_physician_identification_type', 'attending_physician_identifier', 'attending_physician_npi',
            'attending_physician_entity_relationship_code', 'attending_physician_entity_identifier_code',
            
            'operating_physician_entity_type', 'operating_physician_last_name', 'operating_physician_first_name', 'operating_physician_middle_name',
            'operating_physician_name_prefix', 'operating_physician_name_suffix', 'operating_physician_identification_type', 'operating_physician_identifier', 'operating_physician_npi',
            'operating_physician_entity_relationship_code', 'operating_physician_entity_identifier_code',
            
            'primary_care_physician_entity_type', 'primary_care_physician_last_name', 'primary_care_physician_first_name', 'primary_care_physician_middle_name',
            'primary_care_physician_name_prefix', 'primary_care_physician_name_suffix', 'primary_care_physician_identification_type', 'primary_care_physician_identifier',
            'primary_care_physician_entity_relationship_code', 'primary_care_physician_entity_identifier_code',

            # === OTHER ENTITIES ===
            'crossover_carrier_identification_type', 'crossover_carrier_identifier', 'crossover_carrier_last_name',
            'corrected_payer_identification_type', 'corrected_payer_identifier', 'corrected_payer_last_name',
            'corrected_priority_payer_entity_type', 'corrected_priority_payer_last_name', 'corrected_priority_payer_first_name', 'corrected_priority_payer_middle_name',
            'corrected_priority_payer_name_prefix', 'corrected_priority_payer_name_suffix', 'corrected_priority_payer_identification_type', 'corrected_priority_payer_identifier',
            'corrected_priority_payer_entity_relationship_code', 'corrected_priority_payer_entity_identifier_code',
            'claims_contact_name', 'claims_contact_type', 'claims_contact_number',

            # === REFERENCE INFORMATION ===
            'receiver_identification', 'version_identification', 'group_control_number', 'plan_coverage',
            'line_control_number', 'federal_tax_id', 'payee_identification_number', 'billing_type',
            'national_provider_identifier', 'provider_commercial_number', 'location_number',
            'pharmacy_prescription_number', 'authorization_number', 'prior_authorization_number',
            'original_reference_number', 'health_insurance_policy_number', 'health_insurance_rating_account_number',
            'payer_identification_number', 'reconsideration_reason_code',

            # === DATE INFORMATION ===
            'production_date', 'service_date_from', 'service_date_to', 'service_date',
            'claim_received_date', 'coverage_expiration_date', 'statement_date_from', 'statement_date_to',
            'discharge_date', 'admission_date',

            # === PROVIDER SUMMARY (TS3) ===
            'provider_summary_id', 'facility_type_code', 'fiscal_period_date', 'total_claim_count',
            'total_claim_charge_amount', 'total_covered_charge_amount', 'total_noncovered_charge_amount',
            'total_denied_charge_amount', 'total_provider_payment_amount', 'total_approved_amount',
            'total_allowed_amount', 'total_medicare_amount', 'total_patient_responsibility_amount',
            'total_patient_payment_amount', 'total_adjustment_amount', 'total_grievance_amount',
            'total_appeal_amount', 'adjustment_indicator',

            # === PROVIDER SUMMARY (TS2) ===
            'ts2_provider_summary_id', 'ts2_facility_type_code', 'ts2_fiscal_period_date', 'ts2_total_claim_count',
            'ts2_total_claim_charge_amount', 'ts2_total_covered_charge_amount', 'ts2_total_noncovered_charge_amount',
            'ts2_total_denied_charge_amount', 'ts2_total_provider_payment_amount', 'ts2_total_approved_amount',
            'ts2_total_allowed_amount', 'ts2_total_medicare_amount', 'ts2_total_patient_responsibility_amount',
            'ts2_total_patient_payment_amount', 'ts2_total_adjustment_amount', 'ts2_total_grievance_amount',
            'ts2_total_appeal_amount', 'ts2_adjustment_indicator',

            # === CLAIM AMOUNT INFORMATION ===
            'coverage_amount', 'allowed_amount', 'other_subscriber_amount', 'total_actual_adjudicated_amount',
            'total_submitted_amount', 'non_covered_charge_amount', 'discount_amount', 'per_diem_limit_amount',
            'patient_paid_amount', 'interest_amount', 'total_approved_amount',

            # === SUPPLEMENTAL AMOUNTS ===
            'supplemental_amt1_type', 'supplemental_amt1_amount', 'supplemental_amt2_type', 'supplemental_amt2_amount',
            'supplemental_amt3_type', 'supplemental_amt3_amount', 'supplemental_amt4_type', 'supplemental_amt4_amount',
            'supplemental_amt5_type', 'supplemental_amt5_amount',

            # === CLAIM ADJUSTMENTS ===
            'adj1_group', 'adj1_reason_code', 'adj1_amount', 'adj1_quantity',
            'adj2_group', 'adj2_reason_code', 'adj2_amount', 'adj2_quantity',
            'adj3_group', 'adj3_reason_code', 'adj3_amount', 'adj3_quantity',
            'adj4_group', 'adj4_reason_code', 'adj4_amount', 'adj4_quantity',
            'adj5_group', 'adj5_reason_code', 'adj5_amount', 'adj5_quantity',
            'adj6_group', 'adj6_reason_code', 'adj6_amount', 'adj6_quantity',

            # === PROVIDER LEVEL ADJUSTMENTS (PLB) ===
            'provider_level_adjustment_total', 'provider_level_adjustment_count',

            # === MEDICARE INFORMATION (MIA/MOA) ===
            'mia_covered_days_count', 'mia_pps_operating_outlier_amount', 'mia_lifetime_psychiatric_days_count',
            'mia_drg_amount', 'mia_remark_code', 'mia_disproportionate_share_amount', 'mia_msp_pass_through_amount',
            'mia_pps_capital_amount', 'mia_cost_report_day_count',
            'moa_reimbursement_rate', 'moa_hcpcs_payable_amount', 'moa_remark_code',
            'moa_end_stage_renal_disease_payment_amount', 'moa_nonpayable_professional_component_amount',

            # === QUANTITY INFORMATION ===
            'qty_covered_actual', 'qty_covered_days', 'qty_lifetime_reserve_actual', 'qty_lifetime_reserve_estimated',
            'qty_non_covered_actual', 'qty_non_covered_estimated', 'qty_not_replaced_blood_units', 'qty_outlier_days',
            'qty_prescription', 'qty_visits',

            # === REMARK CODES (CLAIM LEVEL) ===
            'remark_code1', 'remark_code1_qualifier', 'remark_code2', 'remark_code2_qualifier',
            'remark_code3', 'remark_code3_qualifier', 'remark_code4', 'remark_code4_qualifier',
            'remark_code5', 'remark_code5_qualifier',

            # === CALCULATED TOTALS ===
            'calculated_total_line_charges', 'calculated_total_line_payments', 'calculated_total_line_adjustments',

            # === SERVICE LINE INFORMATION ===
            'line_procedure_code_type', 'line_procedure_code',
            'line_procedure_modifier1_code', 'line_procedure_modifier2_code', 'line_procedure_modifier3_code', 'line_procedure_modifier4_code',
            'line_revenue_code', 'line_charge_amount', 'line_paid_amount', 'line_unit_count', 'line_allowed_amount', 'line_quantity',

            # === ORIGINAL SERVICE INFORMATION ===
            'line_original_procedure_code', 'line_original_procedure_modifier1_code', 'line_original_procedure_modifier2_code',
            'line_original_procedure_modifier3_code', 'line_original_procedure_modifier4_code', 'line_original_revenue_code', 'line_original_unit_count',

            # === LINE DATE INFORMATION ===
            'line_service_date_from', 'line_service_date_to',

            # === LINE ADJUSTMENTS ===
            'line_adj1_group', 'line_adj1_reason_code', 'line_adj1_amount', 'line_adj1_quantity',
            'line_adj2_group', 'line_adj2_reason_code', 'line_adj2_amount', 'line_adj2_quantity',
            'line_adj3_group', 'line_adj3_reason_code', 'line_adj3_amount', 'line_adj3_quantity',
            'line_adj4_group', 'line_adj4_reason_code', 'line_adj4_amount', 'line_adj4_quantity',
            'line_adj5_group', 'line_adj5_reason_code', 'line_adj5_amount', 'line_adj5_quantity',
            'line_adj6_group', 'line_adj6_reason_code', 'line_adj6_amount', 'line_adj6_quantity',

            # === LINE PROVIDER INFORMATION ===
            'line_rendering_provider_entity_type', 'line_rendering_provider_last_name', 'line_rendering_provider_first_name', 'line_rendering_provider_middle_name',
            'line_rendering_provider_name_prefix', 'line_rendering_provider_name_suffix', 'line_rendering_provider_identification_type', 'line_rendering_provider_identifier', 'line_rendering_provider_npi',
            'line_rendering_provider_entity_relationship_code', 'line_rendering_provider_entity_identifier_code',
            
            'line_billing_provider_entity_type', 'line_billing_provider_last_name', 'line_billing_provider_first_name', 'line_billing_provider_middle_name',
            'line_billing_provider_name_prefix', 'line_billing_provider_name_suffix', 'line_billing_provider_identification_type', 'line_billing_provider_identifier', 'line_billing_provider_npi',
            'line_billing_provider_entity_relationship_code', 'line_billing_provider_entity_identifier_code',
            
            'line_coordinated_care_provider_entity_type', 'line_coordinated_care_provider_last_name', 'line_coordinated_care_provider_first_name', 'line_coordinated_care_provider_middle_name',
            'line_coordinated_care_provider_name_prefix', 'line_coordinated_care_provider_name_suffix', 'line_coordinated_care_provider_identification_type', 'line_coordinated_care_provider_identifier', 'line_coordinated_care_provider_npi',
            'line_coordinated_care_provider_entity_relationship_code', 'line_coordinated_care_provider_entity_identifier_code',

            # === LINE REFERENCE INFORMATION ===
            'line_control_number', 'line_pharmacy_prescription_number',

            # === LINE QUANTITY INFORMATION ===
            'line_qty_covered_actual', 'line_qty_covered_days', 'line_qty_lifetime_reserve_actual', 'line_qty_lifetime_reserve_estimated',
            'line_qty_non_covered_actual', 'line_qty_non_covered_estimated', 'line_qty_not_replaced_blood_units', 'line_qty_outlier_days',
            'line_qty_prescription', 'line_qty_visits',

            # === LINE REMARK CODES ===
            'line_remark_code1', 'line_remark_code1_qualifier', 'line_remark_code2', 'line_remark_code2_qualifier',
            'line_remark_code3', 'line_remark_code3_qualifier', 'line_remark_code4', 'line_remark_code4_qualifier',
            'line_remark_code5', 'line_remark_code5_qualifier',
        ]

        with open(self.output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for claim in self.claims:
                row = {field: claim.get(field, '') for field in fieldnames}
                writer.writerow(row)

def main():
    if len(sys.argv) != 3:
        print("Usage: python 835_parser_patched.py input_file.edi output_file.csv")
        sys.exit(1)
    input_file = sys.argv[1]
    output_file = sys.argv[2]
    print(f"Processing 835 EDI file: {input_file}")
    parser = EDI835Parser(input_file, output_file)
    try:
        parser.process_file()
        parser.write_csv()
        print(f"Successfully converted {len(parser.claims)} payment records to CSV: {output_file}")
        if parser.provider_adjustments:
            print(f"Found {len(parser.provider_adjustments)} provider-level adjustments (PLB).")
        if parser.errors:
            print(f"Warnings: {len(parser.errors)} validation issues (showing first 5):")
            for e in parser.errors[:5]:
                print("  -", e)
    except Exception as e:
        import traceback
        print(f"Error processing file: {e}")
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
