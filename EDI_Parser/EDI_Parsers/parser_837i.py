"""
Combined EDI 837 Healthcare Claim to CSV Converter
Converts EDI 837 institutional (837I) and professional (837P) claim files to CSV format with comprehensive segment coverage
"""

import csv
import sys
import re
import logging
from datetime import datetime
from collections import defaultdict
from pathlib import Path

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def parse_837i_file(input_file, output_file):
    """Parse an 837 EDI file (837I or 837P) and convert it to CSV. Returns True if successful."""
    try:
        parser = EDI837Parser(input_file, output_file)
        parser.process_file()
        parser.write_csv()
        return True
    except Exception as e:
        print(f"Error parsing 837 file: {e}")
        return False

class EDI837Parser:
    def __init__(self, input_file, output_file):
        self.input_file = input_file
        self.output_file = output_file
        self.header_claim = {}  # Shared header data for all claims in transaction
        self.current_claim = {}
        self.service_lines = []
        self.claims = []
        self.last_nm1_entity = None
        self.hl_stack = []  # To track HL segments and their levels
        self.last_segment = ''
        self.errors = []
        self.line_number = 0
        
        # Delimiters (will be overridden by ISA detection)
        self.segment_term = '~'
        self.element_sep = '*'
        self.component_sep = ':'
        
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
        """Parse a segment into its elements"""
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
        """Reset current claim data"""
        self.current_claim = defaultdict(str)
        self.service_lines = []

    def reset_transaction(self):
        """Reset transaction data"""
        self.header_claim = defaultdict(str)
        self.reset_claim()

    def _save_current_claim(self):
        """Save the current claim with service lines to claims list"""
        if self.current_claim:
            # Generate unique ID if not present
            if 'id' not in self.current_claim:
                self.current_claim['id'] = f"CLM_{len(self.claims) + 1:06d}"
            self.current_claim['file_name'] = Path(self.input_file).name

            # SE segment info (if available)
            if hasattr(self, 'se_segment_count'):
                self.current_claim['se_segment_count'] = self.se_segment_count
                self.current_claim['se_transaction_control_number'] = self.se_transaction_control_number

            # Save claim with service lines
            if self.service_lines:
                for i, line in enumerate(self.service_lines, 1):
                    claim_copy = self.current_claim.copy()
                    claim_copy['service_line_number'] = str(i)
                    # Add line-specific fields
                    for key, value in line.items():
                        claim_copy[key] = value
                    self.claims.append(claim_copy)
            else:
                # No service lines, just add the claim header
                self.current_claim['service_line_number'] = '0'
                self.claims.append(self.current_claim)
        
    def parse_date(self, date_str, format_code=None):
        """Convert EDI date to standard format"""
        if not date_str or date_str == '':
            return ''
        
        try:
            if format_code == 'D8' or len(date_str) == 8:
                # YYYYMMDD format
                return f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]}"
            elif format_code == 'RD8' and '-' in date_str:
                # Date range YYYYMMDD-YYYYMMDD
                dates = date_str.split('-')
                return f"{self.parse_date(dates[0])} to {self.parse_date(dates[1])}"
            elif format_code == 'DT' and len(date_str) >= 12:
                # YYYYMMDDHHMM format
                return f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]} {date_str[8:10]}:{date_str[10:12]}"
            elif format_code == 'TM' and len(date_str) == 4:
                # HHMM format
                return f"{date_str[0:2]}:{date_str[2:4]}"
            elif len(date_str) == 6 and date_str.isdigit():
                # 6-digit YYMMDD
                year = int(date_str[0:2])
                century = 2000 if year <= 50 else 1900
                return f"{century+year}-{date_str[2:4]}-{date_str[4:6]}"
        except Exception as e:
            logger.warning(f"Date parse error '{date_str}': {e}")
        
        return date_str

    def validate_elements(self, elements, min_required, segment_id):
        if len(elements) < min_required:
            error_msg = f"Line {self.line_number}: {segment_id} has {len(elements)} elements, needs {min_required}"
            logger.warning(error_msg)
            self.errors.append(error_msg)
            return False
        return True
    
    def process_file(self):
        """Main processing function"""
        with open(self.input_file, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        self._detect_delimiters(content)
        
        # Normalize and split into segments
        normalized = content.replace(self.segment_term + '\n', self.segment_term).replace(self.segment_term + '\r', self.segment_term)
        segments = [s for s in normalized.split(self.segment_term) if s.strip()]
        
        current_hl_level = ''
        current_subscriber_level = ''
        diagnosis_counter = 1
        procedure_counter = 1
        line_counter = 0
        
        for segment in segments:
            self.line_number += 1
            if not segment.strip():
                continue
                
            elements = self.parse_segment(segment)
            segment_id = elements[0]
            
            # Process each segment type
            if segment_id == 'ISA':
                self.process_isa_segment(elements)
            elif segment_id == 'GS':
                self.process_gs_segment(elements)
            elif segment_id == 'ST':
                self.process_st_segment(elements)
            elif segment_id == 'BHT':
                self.process_bht_segment(elements)
            elif segment_id == 'HL':
                current_hl_level, current_subscriber_level = self.process_hl_segment(elements)
            elif segment_id == 'NM1':
                self.process_nm1_segment(elements, current_subscriber_level)
            elif segment_id == 'PER':
                self.process_per_segment(elements, current_hl_level)
            elif segment_id == 'N3':
                self.process_n3_segment(elements, current_hl_level, current_subscriber_level)
            elif segment_id == 'N4':
                self.process_n4_segment(elements, current_hl_level, current_subscriber_level)
            elif segment_id == 'REF':
                self.process_ref_segment(elements, current_hl_level, current_subscriber_level)
            elif segment_id == 'SBR':
                self.process_sbr_segment(elements)
            elif segment_id == 'OI':
                self.process_oi_segment(elements, current_subscriber_level)
            elif segment_id == 'DMG':
                self.process_dmg_segment(elements, current_hl_level, current_subscriber_level)
            elif segment_id == 'PAT':
                self.process_pat_segment(elements)
            elif segment_id == 'CLM':
                self.process_clm_segment(elements)
            elif segment_id == 'DTP':
                self.process_dtp_segment(elements, current_hl_level, current_subscriber_level)
            elif segment_id == 'CL1':
                self.process_cl1_segment(elements)
            elif segment_id == 'AMT':
                self.process_amt_segment(elements)
            elif segment_id == 'HI':
                self.process_hi_segment(elements)
            elif segment_id == 'NTE':
                self.process_nte_segment(elements)
            elif segment_id == 'LX':
                self.process_lx_segment(elements, line_counter)
                line_counter += 1
            elif segment_id == 'SV1':
                self.process_sv1_segment(elements)
            elif segment_id == 'SV2':
                self.process_sv2_segment(elements)
            elif segment_id == 'LIN':
                self.process_lin_segment(elements)
            elif segment_id == 'CTP':
                self.process_ctp_segment(elements)
            elif segment_id == 'PRV':
                self.process_prv_segment(elements)
            elif segment_id == 'CAS':
                self.process_cas_segment(elements, current_subscriber_level)
            elif segment_id == 'SVD':
                self.process_svd_segment(elements)
            elif segment_id == 'MIA':
                self.process_mia_segment(elements)
            elif segment_id == 'MOA':
                self.process_moa_segment(elements)
            elif segment_id == 'K3':
                self.process_k3_segment(elements)
            elif segment_id == 'TRN':
                self.process_trn_segment(elements)
            elif segment_id == 'CAT':
                self.process_cat_segment(elements)
            elif segment_id == 'EFI':
                self.process_efi_segment(elements)
            elif segment_id == 'NX1':
                self.process_nx1_segment(elements)
            elif segment_id == 'BGN':
                self.process_bgn_segment(elements)
            elif segment_id == 'PWK':
                self.process_pwk_segment(elements)
            elif segment_id == 'SE':
                self.process_se_segment(elements)
                diagnosis_counter = 1
                procedure_counter = 1
                line_counter = 0
            elif segment_id == 'CUR':
                self.process_cur_segment(elements)
            elif segment_id == 'QTY':
                self.process_qty_segment(elements)
            elif segment_id == 'PLB':
                self.process_plb_segment(elements)
            elif segment_id == 'RX1':
                self.process_rx1_segment(elements)
            elif segment_id == 'GE':
                self.process_ge_segment(elements)
            elif segment_id == 'IEA':
                self.process_iea_segment(elements)
            
            # Track last segment for context
            self.last_segment = segment_id

    def process_isa_segment(self, elements):
        """Process ISA (Interchange Control Header) segment"""
        if not self.validate_elements(elements, 16, 'ISA'):
            return
        self.header_claim.update({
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
        """Process GS (Functional Group Header) segment"""
        if not self.validate_elements(elements, 8, 'GS'):
            return
        self.header_claim.update({
            'gs_functional_id': elements[1] if len(elements) > 1 else '',
            'gs_sender_code': elements[2] if len(elements) > 2 else '',
            'gs_receiver_code': elements[3] if len(elements) > 3 else '',
            'gs_date': self.parse_date(elements[4], 'D8') if len(elements) > 4 else '',
            'gs_time': elements[5] if len(elements) > 5 else '',
            'gs_group_control': elements[6] if len(elements) > 6 else '',
            'gs_responsible_agency': elements[7] if len(elements) > 7 else '',
            'gs_version': elements[8] if len(elements) > 8 else ''
        })

    def process_st_segment(self, elements):
        """Process ST (Transaction Set Header) segment"""
        self.reset_transaction()
        self.header_claim['transaction_identifier_code'] = elements[1] if len(elements) > 1 else ''
        self.header_claim['transaction_control_number'] = elements[2] if len(elements) > 2 else ''
        self.header_claim['implementation_convention_reference'] = elements[3] if len(elements) > 3 else ''

    def process_bht_segment(self, elements):
        """Process BHT (Beginning of Hierarchical Transaction) segment"""
        self.header_claim.update({
            'hierarchical_structure_code': elements[1] if len(elements) > 1 else '',
            'transaction_set_purpose_code': elements[2] if len(elements) > 2 else '',
            'originator_application_transaction_id': elements[3] if len(elements) > 3 else '',
            'transaction_set_creation_date': self.parse_date(elements[4], 'D8') if len(elements) > 4 else '',
            'transaction_set_creation_time': elements[5] if len(elements) > 5 else '',
            'claim_or_encounter_identifier': elements[6] if len(elements) > 6 else ''
        })

    def process_hl_segment(self, elements):
        """Process HL (Hierarchical Level) segment"""
        hl_id = elements[1] if len(elements) > 1 else ''
        hl_parent_id = elements[2] if len(elements) > 2 else ''
        hl_level_code = elements[3] if len(elements) > 3 else ''
        hl_child_code = elements[4] if len(elements) > 4 else ''
        
        # Store in claim based on level
        if hl_level_code == '20':  # Billing Provider Level
            self.header_claim.update({
                'billing_hl_id': hl_id,
                'billing_hl_parent_id': hl_parent_id,
                'billing_hl_level_code': hl_level_code,
                'billing_hl_child_code': hl_child_code
            })
            current_subscriber_level = 'billing'
        elif hl_level_code == '22':  # Subscriber Level
            self.header_claim.update({
                'subscriber_hl_id': hl_id,
                'subscriber_hl_parent_id': hl_parent_id,
                'subscriber_hl_level_code': hl_level_code,
                'subscriber_hl_child_code': hl_child_code
            })
            current_subscriber_level = 'subscriber'
        elif hl_level_code == '23':  # Patient/Dependent Level
            self.header_claim.update({
                'patient_hl_id': hl_id,
                'patient_hl_parent_id': hl_parent_id,
                'patient_hl_level_code': hl_level_code,
                'patient_hl_child_code': hl_child_code
            })
            current_subscriber_level = 'patient'
        
        # Update the HL stack for tracking
        self.hl_stack.append({
            'hl_id': hl_id,
            'parent_id': hl_parent_id,
            'level_code': hl_level_code,
            'child_code': hl_child_code,
            'subscriber_level': current_subscriber_level
        })
        
        return hl_level_code, current_subscriber_level

    def process_nm1_segment(self, elements, current_subscriber_level):
        """Process NM1 (Individual or Organizational Name) segment - Enhanced"""
        if not self.validate_elements(elements, 4, 'NM1'):
            return
            
        entity_code = elements[1] if len(elements) > 1 else ''
        self.last_nm1_entity = entity_code
        
        # Common fields for all entities
        common_fields = {
            'entity_type': elements[2] if len(elements) > 2 else '',
            'last_name': elements[3] if len(elements) > 3 else '',
            'first_name': elements[4] if len(elements) > 4 else '',
            'middle_name': elements[5] if len(elements) > 5 else '',
            'name_prefix': elements[6] if len(elements) > 6 else '',
            'name_suffix': elements[7] if len(elements) > 7 else '',
            'identification_type': elements[8] if len(elements) > 8 else '',
            'identifier': elements[9] if len(elements) > 9 else '',
            'entity_relationship_code': elements[10] if len(elements) > 10 else '',
            'entity_identifier_code': elements[11] if len(elements) > 11 else ''
        }
        
        # Map entity codes to field prefixes
        entity_mappings = {
            # Submitter/Receiver
            '41': 'submitter',
            '40': 'receiver',
            # Billing Provider
            '85': 'billing_provider',
            # Subscriber/Patient
            'IL': 'subscriber' if current_subscriber_level == 'subscriber' else 'other_subscriber',
            'QC': 'patient',
            # Payers
            'PR': 'subscriber_payer' if current_subscriber_level == 'subscriber' else 'other_subscriber_payer',
            # Providers
            '71': 'attending_provider',
            '72': 'operating_physician',
            'DN': 'referring_provider',
            '82': 'rendering_provider',
            '77': 'service_facility',
            # Other entities that might appear
            'DN': 'referring_provider',
            'P3': 'primary_care_provider',
            'GB': 'primary_care_physician',
            'FA': 'facility',
            'LI': 'laboratory',
            'TT': 'crossover_carrier'
        }
        
        prefix = entity_mappings.get(entity_code, f'unknown_entity_{entity_code}')
        
        # Apply common fields with prefix
        target = self.header_claim if entity_code in ['41', '40', '85'] else self.current_claim
        for field, value in common_fields.items():
            target[f'{prefix}_{field}'] = value

    def process_per_segment(self, elements, current_hl_level):
        """Process PER (Administrative Communications Contact) segment - Enhanced"""
        if len(elements) < 3:
            return
            
        contact_function = elements[1] if len(elements) > 1 else ''
        contact_name = elements[2] if len(elements) > 2 else ''
        
        # Determine context based on HL level
        if current_hl_level == '20':  # Billing Provider
            if contact_function == 'IC':  # Information Contact
                self.header_claim['billing_provider_information_contact_name'] = contact_name
            elif contact_function == 'BL':  # Billing Contact
                self.header_claim['billing_provider_billing_contact_name'] = contact_name
            else:
                # Generic contact
                if not self.header_claim.get('billing_provider_contact1_name'):
                    self.header_claim['billing_provider_contact1_name'] = contact_name
                    # Process contact methods
                    contact_idx = 3
                    contact_num = 1
                    while contact_idx < len(elements) - 1 and contact_num <= 3:
                        contact_type = elements[contact_idx] if contact_idx < len(elements) else ''
                        contact_value = elements[contact_idx + 1] if contact_idx + 1 < len(elements) else ''
                        if contact_type and contact_value:
                            self.header_claim[f'billing_provider_contact1_contact_number{contact_num}_type'] = contact_type
                            self.header_claim[f'billing_provider_contact1_contact_number{contact_num}_number'] = contact_value
                            contact_num += 1
                        contact_idx += 2
                elif not self.header_claim.get('billing_provider_contact2_name'):
                    self.header_claim['billing_provider_contact2_name'] = contact_name

    def process_n3_segment(self, elements, current_hl_level, current_subscriber_level):
        """Process N3 (Address Information) segment - Enhanced"""
        address_line1 = elements[1] if len(elements) > 1 else ''
        address_line2 = elements[2] if len(elements) > 2 else ''
        
        # Determine context based on last NM1 entity and HL level
        target = self.header_claim if current_hl_level == '20' else self.current_claim
        if self.last_nm1_entity == 'PR':  # Payer address
            if current_subscriber_level == 'subscriber':
                target['subscriber_payer_address_line'] = address_line1
                target['subscriber_payer_address_line2'] = address_line2
            else:
                target['other_subscriber_payer_address_line'] = address_line1
                target['other_subscriber_payer_address_line2'] = address_line2
        elif current_hl_level == '20':  # Billing Provider
            target['billing_provider_address_line'] = address_line1
            target['billing_provider_address_line2'] = address_line2
        elif current_hl_level == '22':  # Subscriber
            if current_subscriber_level == 'subscriber':
                target['subscriber_address_line'] = address_line1
                target['subscriber_address_line2'] = address_line2
            else:
                target['other_subscriber_address_line'] = address_line1
                target['other_subscriber_address_line2'] = address_line2
        elif current_hl_level == '23':  # Patient
            target['patient_address_line'] = address_line1
            target['patient_address_line2'] = address_line2

    def process_n4_segment(self, elements, current_hl_level, current_subscriber_level):
        """Process N4 (Geographic Location) segment - Enhanced"""
        city = elements[1] if len(elements) > 1 else ''
        state = elements[2] if len(elements) > 2 else ''
        zip_code = elements[3] if len(elements) > 3 else ''
        country_code = elements[4] if len(elements) > 4 else ''
        
        # Determine context based on last NM1 entity and HL level
        target = self.header_claim if current_hl_level == '20' else self.current_claim
        if self.last_nm1_entity == 'PR':  # Payer address
            if current_subscriber_level == 'subscriber':
                target['subscriber_payer_address_city'] = city
                target['subscriber_payer_address_state_code'] = state
                target['subscriber_payer_address_zip_code'] = zip_code
                target['subscriber_payer_address_country_code'] = country_code
            else:
                target['other_subscriber_payer_address_city'] = city
                target['other_subscriber_payer_address_state_code'] = state
                target['other_subscriber_payer_address_zip_code'] = zip_code
                target['other_subscriber_payer_address_country_code'] = country_code
        elif current_hl_level == '20':  # Billing Provider
            target['billing_provider_address_city'] = city
            target['billing_provider_address_state_code'] = state
            target['billing_provider_address_zip_code'] = zip_code
            target['billing_provider_address_country_code'] = country_code
        elif current_hl_level == '22':  # Subscriber
            if current_subscriber_level == 'subscriber':
                target['subscriber_address_city'] = city
                target['subscriber_address_state_code'] = state
                target['subscriber_address_zip_code'] = zip_code
                target['subscriber_address_country_code'] = country_code
            else:
                target['other_subscriber_address_city'] = city
                target['other_subscriber_address_state_code'] = state
                target['other_subscriber_address_zip_code'] = zip_code
                target['other_subscriber_address_country_code'] = country_code
        elif current_hl_level == '23':  # Patient
            target['patient_address_city'] = city
            target['patient_address_state_code'] = state
            target['patient_address_zip_code'] = zip_code
            target['patient_address_country_code'] = country_code

    def process_ref_segment(self, elements, current_hl_level, current_subscriber_level):
        """Process REF (Reference Information) segment - Comprehensive"""
        if len(elements) < 3:
            return
            
        ref_qualifier = elements[1] if len(elements) > 1 else ''
        ref_value = elements[2] if len(elements) > 2 else ''
        ref_description = elements[3] if len(elements) > 3 else ''
        
        # Comprehensive REF qualifier mappings
        ref_mappings = {
            # Provider identifiers
            'EI': 'tax_id',
            'SY': 'ssn',
            'TJ': 'federal_tax_id',
            '0B': 'state_license_number',
            '1G': 'provider_upin',
            'G2': 'provider_commercial_number',
            'LU': 'location_number',
            'B3': 'state_industrial_accident_number',
            'ZZ': 'mutually_defined',
            # Claim identifiers
            'EA': 'medical_record_number',
            'EJ': 'patient_account_number',
            'F8': 'original_reference_number',
            '2U': 'payer_claim_control_number',
            'BLT': 'billing_type',
            'G1': 'prior_authorization_number',
            'G3': 'predetermination_of_benefits_number',
            '9F': 'referral_number',
            '9A': 'repriced_claim_number',
            '9C': 'adjusted_repriced_claim_number',
            'D9': 'claim_identifier_transmission_intermediary',
            'P4': 'demonstration_project_identifier',
            '1J': 'care_plan_oversight_number',
            '4N': 'service_authorization_exception_code',
            'EW': 'mammography_certification_number',
            'X4': 'clia_number',
            'G4': 'pro_approval_number',
            'Y4': 'property_casualty_claim_number',
            'LX': 'investigational_device_exemption_number',
            # Line level identifiers
            '6R': 'line_item_control_number',
            'PQ': 'pharmacy_prescription_number',
            'BB': 'authorization_number',
            # Other identifiers
            'HPI': 'health_insurance_policy_number',
            'BQ': 'health_insurance_rating_account_number',
            'CE': 'plan_coverage_description',
            'FY': 'policy_number',
            'IG': 'insurance_policy_number',
            'SJ': 'secondary_coverage_certificate_number',
        }
        
        # Determine context and apply mapping
        at_service_line = len(self.service_lines) > 0
        
        if ref_qualifier == '6R' and at_service_line:
            # Line item control number goes to service line
            self.service_lines[-1]['line_item_control_number'] = ref_value
        elif ref_qualifier in ['SY']:
            # SSN - context dependent
            if current_hl_level == '22':  # Subscriber level
                if current_subscriber_level == 'subscriber':
                    self.current_claim['subscriber_ssn'] = ref_value
                else:
                    self.current_claim['other_subscriber_ssn'] = ref_value
            elif current_hl_level == '23':  # Patient level
                self.current_claim['patient_ssn'] = ref_value
        elif ref_qualifier in ['EI', 'TJ']:
            # Tax ID - context dependent
            if current_hl_level == '20':
                self.header_claim['billing_provider_tax_id'] = ref_value
            else:
                field_name = ref_mappings.get(ref_qualifier, f'unknown_ref_{ref_qualifier}')
                self.current_claim[field_name] = ref_value
        else:
            # Standard mapping
            field_name = ref_mappings.get(ref_qualifier, f'unknown_ref_{ref_qualifier}')
            if at_service_line and ref_qualifier in ['6R', 'PQ', 'BB']:
                self.service_lines[-1][f'line_{field_name}'] = ref_value
            else:
                self.current_claim[field_name] = ref_value
        
        # Store description if available
        if ref_description:
            field_name = ref_mappings.get(ref_qualifier, f'unknown_ref_{ref_qualifier}')
            self.current_claim[f'{field_name}_description'] = ref_description

    def process_sbr_segment(self, elements):
        """Process SBR (Subscriber Information) segment"""
        self.current_claim.update({
            'subscriber_payer_responsibility_sequence': elements[1] if len(elements) > 1 else '',
            'subscriber_relationship_type': elements[2] if len(elements) > 2 else '',
            'subscriber_group_or_policy_number': elements[3] if len(elements) > 3 else '',
            'subscriber_group_name': elements[4] if len(elements) > 4 else '',
            'subscriber_insurance_type_code': elements[5] if len(elements) > 5 else '',
            'subscriber_coordination_of_benefits_code': elements[6] if len(elements) > 6 else '',
            'subscriber_yes_no_condition_response_code': elements[7] if len(elements) > 7 else '',
            'subscriber_employment_status_code': elements[8] if len(elements) > 8 else '',
            'subscriber_claim_filing_indicator_code': elements[9] if len(elements) > 9 else ''
        })

    def process_oi_segment(self, elements, current_subscriber_level):
        """Process OI (Other Health Insurance Information) segment"""
        prefix = 'subscriber' if current_subscriber_level == 'subscriber' else 'other_subscriber'
        
        self.current_claim.update({
            f'{prefix}_claim_filing_indicator_code_oi': elements[1] if len(elements) > 1 else '',
            f'{prefix}_claim_submission_reason_code': elements[2] if len(elements) > 2 else '',
            f'{prefix}_benefits_assignment_certification_indicator': elements[3] if len(elements) > 3 else '',
            f'{prefix}_patient_signature_source_code': elements[4] if len(elements) > 4 else '',
            f'{prefix}_provider_agreement_code': elements[5] if len(elements) > 5 else '',
            f'{prefix}_release_of_information_code': elements[6] if len(elements) > 6 else ''
        })

    def process_dmg_segment(self, elements, current_hl_level, current_subscriber_level):
        """Process DMG (Demographic Information) segment"""
        date_qualifier = elements[1] if len(elements) > 1 else ''
        birth_date = elements[2] if len(elements) > 2 else ''
        gender = elements[3] if len(elements) > 3 else ''
        marital_status = elements[4] if len(elements) > 4 else ''
        race_ethnicity = elements[5] if len(elements) > 5 else ''
        citizenship_status = elements[6] if len(elements) > 6 else ''
        country_code = elements[7] if len(elements) > 7 else ''
        basis_of_verification = elements[8] if len(elements) > 8 else ''
        quantity = elements[9] if len(elements) > 9 else ''
        
        if current_hl_level == '22':  # Subscriber
            prefix = 'subscriber' if current_subscriber_level == 'subscriber' else 'other_subscriber'
            self.current_claim[f'{prefix}_birth_date'] = self.parse_date(birth_date, 'D8')
            self.current_claim[f'{prefix}_gender'] = gender
            self.current_claim[f'{prefix}_marital_status'] = marital_status
            self.current_claim[f'{prefix}_race_ethnicity'] = race_ethnicity
            self.current_claim[f'{prefix}_citizenship_status'] = citizenship_status
            self.current_claim[f'{prefix}_country_code'] = country_code
        elif current_hl_level == '23':  # Patient
            self.current_claim['patient_birth_date'] = self.parse_date(birth_date, 'D8')
            self.current_claim['patient_gender'] = gender
            self.current_claim['patient_marital_status'] = marital_status
            self.current_claim['patient_race_ethnicity'] = race_ethnicity
            self.current_claim['patient_citizenship_status'] = citizenship_status
            self.current_claim['patient_country_code'] = country_code

    def process_pat_segment(self, elements):
        """Process PAT (Patient Information) segment"""
        self.current_claim.update({
            'patient_relationship_type': elements[1] if len(elements) > 1 else '',
            'patient_location_code': elements[2] if len(elements) > 2 else '',
            'patient_employment_status_code': elements[3] if len(elements) > 3 else '',
            'patient_student_status_code': elements[4] if len(elements) > 4 else '',
            'date_time_format_qualifier': elements[5] if len(elements) > 5 else '',
            'patient_death_date_time': elements[6] if len(elements) > 6 else '',
            'unit_basis_measurement_code': elements[7] if len(elements) > 7 else '',
            'patient_weight': elements[8] if len(elements) > 8 else '',
            'pregnancy_indicator': elements[9] if len(elements) > 9 else ''
        })
        
        # Parse death date if present
        if len(elements) > 6 and elements[6]:
            self.current_claim['patient_death_date'] = self.parse_date(elements[6], 'D8')

    def process_clm_segment(self, elements):
        """Process CLM (Claim Information) segment"""
        # If there's already a claim with CLM data, save it before starting new claim
        if self.current_claim and 'claim_identifier' in self.current_claim and self.current_claim['claim_identifier']:
            self._save_current_claim()

        # Start new claim with header data
        self.reset_claim()
        self.current_claim.update(self.header_claim)

        self.current_claim.update({
            'claim_identifier': elements[1] if len(elements) > 1 else '',
            'claim_charge_amount': elements[2] if len(elements) > 2 else '',
            'claim_filing_indicator_code': elements[3] if len(elements) > 3 else '',
            'non_covered_charge_amount': elements[4] if len(elements) > 4 else ''
        })

        # Parse facility code information (composite)
        if len(elements) > 5 and elements[5]:
            facility_info = elements[5].split('>')
            self.current_claim['facility_type_code'] = facility_info[0] if len(facility_info) > 0 else ''
            self.current_claim['claim_frequency_code'] = facility_info[1] if len(facility_info) > 1 else ''
            self.current_claim['bill_type_code'] = facility_info[2] if len(facility_info) > 2 else ''

        # Additional CLM fields
        self.current_claim.update({
            'provider_signature_indicator': elements[6] if len(elements) > 6 else '',
            'medicare_assignment_code': elements[7] if len(elements) > 7 else '',
            'benefits_assignment_certification': elements[8] if len(elements) > 8 else '',
            'release_of_information_code': elements[9] if len(elements) > 9 else '',
            'patient_signature_source_code': elements[10] if len(elements) > 10 else ''
        })

        # Parse related causes information (composite)
        if len(elements) > 11 and elements[11]:
            causes_info = elements[11].split('>')
            self.current_claim['related_causes_code1'] = causes_info[0] if len(causes_info) > 0 else ''
            self.current_claim['related_causes_code2'] = causes_info[1] if len(causes_info) > 1 else ''
            self.current_claim['related_causes_code3'] = causes_info[2] if len(causes_info) > 2 else ''
            self.current_claim['auto_accident_state_code_related'] = causes_info[3] if len(causes_info) > 3 else ''
            self.current_claim['country_code_related'] = causes_info[4] if len(causes_info) > 4 else ''

        self.current_claim.update({
            'special_program_code': elements[12] if len(elements) > 12 else '',
            'yes_no_condition_response_code': elements[13] if len(elements) > 13 else '',
            'level_of_service_code': elements[14] if len(elements) > 14 else '',
            'yes_no_condition_response_code2': elements[15] if len(elements) > 15 else '',
            'provider_agreement_code': elements[16] if len(elements) > 16 else '',
            'claim_status_code': elements[17] if len(elements) > 17 else '',
            'claim_submission_reason_code': elements[18] if len(elements) > 18 else '',
            'delay_reason_code': elements[19] if len(elements) > 19 else '',
            'auto_accident_state_code': elements[20] if len(elements) > 20 else '',
            'country_code_clm': elements[21] if len(elements) > 21 else ''
        })

    def process_dtp_segment(self, elements, current_hl_level, current_subscriber_level):
        """Process DTP (Date/Time Period) segment - Comprehensive"""
        if len(elements) < 3:
            return
            
        date_type = elements[1] if len(elements) > 1 else ''
        date_format = elements[2] if len(elements) > 2 else ''
        date_value = elements[3] if len(elements) > 3 else ''
        
        # Parse the date value based on format
        if date_format in ('D8', 'RD8', 'DT', 'TM'):
            parsed_date = self.parse_date(date_value, date_format)
        else:
            parsed_date = self.parse_date(date_value)
        
        # Date type mappings
        date_mappings = {
            # Service line level dates
            '472': 'service_date',
            '471': 'prescription_date',
            '150': 'service_period_start',
            '151': 'service_period_end',
            # Subscriber/Patient level dates
            '368': 'date_of_birth',
            '573': 'date_of_death',
            # Claim level dates
            '096': 'discharge_hour',
            '434': 'statement_dates',
            '435': 'admission_date_and_hour',
            '050': 'received_date',
            '431': 'onset_of_current_illness_date',
            '454': 'initial_treatment_date',
            '304': 'latest_visit_date',
            '453': 'acute_manifestation_date',
            '439': 'accident_date',
            '484': 'last_menstrual_period_date',
            '455': 'last_xray_date',
            '314': 'disability_dates',
            '360': 'certification_revision_date',
            '297': 'certification_date',
            '296': 'begin_therapy_date',
            '481': 'estimated_date_of_birth',
            '738': 'most_recent_hemoglobin_date',
            '739': 'most_recent_serum_creatinine_date',
            '461': 'onset_of_similar_illness_date',
            '463': 'acute_manifestation_of_chronic_condition_date',
            '444': 'last_menstrual_period_date',
            '297': 'certification_effective_date',
            '435': 'admission_date',
            '096': 'discharge_date'
        }
        
        field_name = date_mappings.get(date_type)
        if not field_name:
            return
        
        # Determine target based on context
        at_service_line = len(self.service_lines) > 0
        
        if date_type == '472' and at_service_line:  # Service date at line level
            if ' to ' in parsed_date:
                date_parts = parsed_date.split(' to ')
                self.service_lines[-1]['line_service_date_from'] = date_parts[0]
                self.service_lines[-1]['line_service_date_to'] = date_parts[1]
            else:
                self.service_lines[-1]['line_service_date_from'] = parsed_date
                self.service_lines[-1]['line_service_date_to'] = parsed_date
        elif date_type == '471' and at_service_line:  # Prescription date at line level
            self.service_lines[-1]['prescription_date'] = parsed_date
        elif date_type == '368':  # Date of birth - context dependent
            if current_hl_level == '22':  # Subscriber
                prefix = 'subscriber' if current_subscriber_level == 'subscriber' else 'other_subscriber'
                self.current_claim[f'{prefix}_date_of_birth'] = parsed_date
            elif current_hl_level == '23':  # Patient/Dependent
                self.current_claim['patient_date_of_birth'] = parsed_date
        elif date_type == '573':  # Date of death - context dependent
            if current_hl_level == '23':  # Patient
                self.current_claim['patient_date_of_death'] = parsed_date
            else:
                self.current_claim['subscriber_date_of_death'] = parsed_date
        elif date_type == '434':  # Statement dates (range)
            if ' to ' in parsed_date:
                date_parts = parsed_date.split(' to ')
                self.current_claim['statement_date_from'] = date_parts[0]
                self.current_claim['statement_date_to'] = date_parts[1]
            else:
                self.current_claim['statement_date_from'] = parsed_date
                self.current_claim['statement_date_to'] = parsed_date
        elif date_type == '314':  # Disability dates (range)
            if ' to ' in parsed_date:
                date_parts = parsed_date.split(' to ')
                self.current_claim['disability_from_date'] = date_parts[0]
                self.current_claim['disability_to_date'] = date_parts[1]
            else:
                self.current_claim['disability_from_date'] = parsed_date
                self.current_claim['disability_to_date'] = parsed_date
        else:
            # Standard claim level date
            self.current_claim[field_name] = parsed_date

    def process_cl1_segment(self, elements):
        """Process CL1 (Institutional Claim Code) segment"""
        self.current_claim.update({
            'admission_type_code': elements[1] if len(elements) > 1 else '',
            'admission_source_code': elements[2] if len(elements) > 2 else '',
            'patient_status_code': elements[3] if len(elements) > 3 else '',
            'nursing_home_residential_status_code': elements[4] if len(elements) > 4 else ''
        })

    def process_amt_segment(self, elements):
        """Process AMT (Monetary Amount Information) segment - Comprehensive"""
        if len(elements) < 3:
            return
            
        amt_qualifier = elements[1] if len(elements) > 1 else ''
        amt_value = elements[2] if len(elements) > 2 else ''
        
        # Determine if we're at service line level
        at_service_line = len(self.service_lines) > 0 and not any(
            seg in self.last_segment for seg in ['CLM', 'SBR', 'NM1', 'N3', 'N4']
        )
        
        # Amount type mappings
        amount_mappings = {
            'F5': 'patient_amount_paid',
            'EAF': 'estimated_amount_due',
            'D': 'discount_amount',
            'A8': 'covered_actual_amount',
            'NE': 'non_covered_estimated_amount',
            'T': 'tax_amount',
            'T2': 'total_purchased_service_amount',
            'F4': 'postage_claimed_amount',
            'MA': 'medicare_paid_amount_100',
            'MB': 'medicare_paid_amount_80',
            'ZK': 'federal_medicare_payment_mandate_cat1',
            'ZL': 'federal_medicare_payment_mandate_cat2',
            'ZM': 'federal_medicare_payment_mandate_cat3',
            'ZN': 'federal_medicare_payment_mandate_cat4',
            'ZO': 'federal_medicare_payment_mandate_cat5',
            'I': 'approved_amount',
            'AU': 'coverage_amount',
            'D8': 'sales_tax_amount',
            'F2': 'miscellaneous_charges_amount',
            'NL': 'non_covered_charges_amount',
            'KH': 'other_subscriber_amount',
            'B6': 'allowed_amount',
            'T3': 'total_approved_amount'
        }
        
        field_name = amount_mappings.get(amt_qualifier, f'unknown_amt_{amt_qualifier}')
        
        if at_service_line and amt_qualifier in ['EAF', 'D', 'T', 'F4']:
            # Service line level amounts
            self.service_lines[-1][f'line_{field_name}'] = amt_value
        else:
            # Claim level amounts
            self.current_claim[field_name] = amt_value

    def process_hi_segment(self, elements):
        """Process HI (Health Care Diagnosis Code) segment - Comprehensive"""
        for i in range(1, len(elements)):
            if not elements[i]:
                continue
                
            diag_info = elements[i].split('>')
            if len(diag_info) < 2:
                continue
                
            diag_type = diag_info[0]
            diag_code = diag_info[1]
            
            # Process different diagnosis types
            if diag_type in ['ABK', 'BK']:  # Principal Diagnosis
                self.current_claim['principal_diag_code'] = diag_code
            elif diag_type in ['ABJ', 'BJ']:  # Admitting Diagnosis
                self.current_claim['admitting_diag_code'] = diag_code
            elif diag_type in ['ABN', 'APR', 'PR']:  # Reason for Visit
                for n in range(1, 4):
                    if not self.current_claim.get(f'reason_for_visit_diag{n}_code'):
                        self.current_claim[f'reason_for_visit_diag{n}_code'] = diag_code
                        break
            elif diag_type in ['ABQ', 'BQ']:  # External Cause of Injury
                for n in range(1, 4):
                    if not self.current_claim.get(f'external_cause_of_injury_diag{n}_code'):
                        self.current_claim[f'external_cause_of_injury_diag{n}_code'] = diag_code
                        break
            elif diag_type == 'DR':  # DRG Code
                self.current_claim['drg_code'] = diag_code
            elif diag_type in ['ABF', 'BF']:  # Other Diagnoses
                # Try to pull POA from common positions
                poa_indicator = ''
                if len(diag_info) > 2 and diag_info[2] in ['Y', 'N', 'U', 'W', '1']:
                    poa_indicator = diag_info[2]
                elif len(diag_info) > 10 and diag_info[10] == 'Y':
                    poa_indicator = 'Y'
                    
                # Fill next available other_diagN slot (1..25)
                for n in range(1, 26):
                    if not self.current_claim.get(f'other_diag{n}_code'):
                        self.current_claim[f'other_diag{n}_code'] = diag_code
                        if poa_indicator:
                            self.current_claim[f'other_diag{n}_present_on_admission_indicator'] = poa_indicator
                        break
            elif diag_type in ['BBQ', 'BQ', 'BR']:  # Procedures
                proc_code = diag_code
                proc_date = ''
                if len(diag_info) > 3:
                    proc_date = self.parse_date(diag_info[3], diag_info[2] if len(diag_info) > 2 else 'D8')
                
                if diag_type == 'BBQ':  # Principal Procedure
                    self.current_claim['principal_procedure_code'] = proc_code
                    self.current_claim['principal_procedure_occurrence_date'] = proc_date
                else:  # Other Procedures
                    for n in range(1, 7):
                        if not self.current_claim.get(f'other_procedure{n}_code'):
                            self.current_claim[f'other_procedure{n}_code'] = proc_code
                            self.current_claim[f'other_procedure{n}_occurrence_date'] = proc_date
                            break
            elif diag_type == 'BH':  # Occurrences
                occ_code = diag_code
                occ_date = ''
                if len(diag_info) > 3:
                    occ_date = self.parse_date(diag_info[3], diag_info[2] if len(diag_info) > 2 else 'D8')
                
                for n in range(1, 7):
                    if not self.current_claim.get(f'occurrence{n}_code'):
                        self.current_claim[f'occurrence{n}_code'] = occ_code
                        self.current_claim[f'occurrence{n}_occurrence_date'] = occ_date
                        break
            elif diag_type == 'BG':  # Conditions
                for n in range(1, 6):
                    if not self.current_claim.get(f'condition{n}_code'):
                        self.current_claim[f'condition{n}_code'] = diag_code
                        break
            elif diag_type == 'BE':  # Value Codes
                val_code = diag_code
                val_amount = diag_info[4] if len(diag_info) > 4 else ''
                
                for n in range(1, 7):
                    if not self.current_claim.get(f'value_info{n}_code'):
                        self.current_claim[f'value_info{n}_code'] = val_code
                        self.current_claim[f'value_info{n}_amount'] = val_amount
                        break

    def process_nte_segment(self, elements):
        """Process NTE (Note/Special Instruction) segment"""
        note_type = elements[1] if len(elements) > 1 else ''
        note_text = elements[2] if len(elements) > 2 else ''
        
        if note_type == 'ADD':
            self.current_claim['claim_note_additional'] = note_text
        elif note_type == 'PMT':
            self.current_claim['billing_note'] = note_text
        elif note_type == 'DCP':
            self.current_claim['diagnosis_code_pointer_note'] = note_text
        else:
            # Generic note
            for n in range(1, 4):
                if not self.current_claim.get(f'claim_note{n}'):
                    self.current_claim[f'claim_note{n}'] = note_text
                    break

    def process_lx_segment(self, elements, line_counter):
        """Process LX (Service Line Number) segment"""
        line_num = elements[1] if len(elements) > 1 else ''
        service_line = {'line_control_number': line_num}
        self.service_lines.append(service_line)

    def process_sv2_segment(self, elements):
        """Process SV2 (Institutional Service Line) segment - Comprehensive"""
        if not self.service_lines:
            return

        # Set transaction type if not set
        if not self.header_claim.get('transaction_type'):
            self.header_claim['transaction_type'] = '837I'

        line = self.service_lines[-1]
        
        # SV201 - Revenue Code
        line['line_revenue_code'] = elements[1] if len(elements) > 1 else ''
        
        # SV202 - Composite Medical Procedure Identifier
        if len(elements) > 2 and elements[2]:
            proc_info = elements[2].split('>')
            line['line_product_service_id_qualifier'] = proc_info[0] if len(proc_info) > 0 else ''
            line['line_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
            line['line_procedure_modifier1'] = proc_info[2] if len(proc_info) > 2 else ''
            line['line_procedure_modifier2'] = proc_info[3] if len(proc_info) > 3 else ''
            line['line_procedure_modifier3'] = proc_info[4] if len(proc_info) > 4 else ''
            line['line_procedure_modifier4'] = proc_info[5] if len(proc_info) > 5 else ''
        
        # Additional SV2 fields
        line.update({
            'line_charge_amount': elements[3] if len(elements) > 3 else '',
            'line_unit_basis_measurement': elements[4] if len(elements) > 4 else '',
            'line_service_unit_count': elements[5] if len(elements) > 5 else '',
            'line_unit_rate': elements[6] if len(elements) > 6 else '',
            'line_non_covered_charge_amount': elements[7] if len(elements) > 7 else '',
            'line_emergency_indicator': elements[8] if len(elements) > 8 else ''
        })

    def process_sv1_segment(self, elements):
        """Process SV1 (Professional Service Line) segment - Comprehensive"""
        if not self.service_lines:
            return

        # Set transaction type if not set
        if not self.header_claim.get('transaction_type'):
            self.header_claim['transaction_type'] = '837P'

        line = self.service_lines[-1]

        # SV1-01: Composite Medical Procedure Identifier: HC>proc>mod1>mod2>mod3>mod4
        c003 = elements[1] if len(elements) > 1 else ''
        if c003:
            parts = c003.split('>')
            # parts[0] qualifier (e.g., HC), parts[1] code, then modifiers
            line['line_procedure_code_qualifier'] = parts[0] if len(parts) > 0 else ''
            line['line_procedure_code'] = parts[1] if len(parts) > 1 else ''
            # Modifiers up to 4
            for i in range(2, min(len(parts), 6)):
                line[f'line_procedure_modifier{i-1}_code'] = parts[i]

        # SV1-02: Charge
        line['line_charge_amount'] = elements[2] if len(elements) > 2 else ''

        # SV1-03: Unit/Basis (e.g., UN)
        line['line_unit_type'] = elements[3] if len(elements) > 3 else ''

        # SV1-04: Units
        line['line_unit_count'] = elements[4] if len(elements) > 4 else ''

        # SV1-05: Place of Service
        line['line_place_of_service'] = elements[5] if len(elements) > 5 else ''

        # SV1-07: Diagnosis Pointers (1-4), referencing HI order (1-based)
        if len(elements) > 7 and elements[7]:
            raw = elements[7]
            # split on non-digits safely to get positions
            ptrs = [p for p in re.split(r'[^0-9]+', raw) if p]
            for i, p in enumerate(ptrs[:4], start=1):
                line[f'line_diagnosis_pointer{i}'] = p
                # Optionally resolve pointers to codes if we have an ordered list
                try:
                    idx = int(p) - 1
                    diag_order = self.current_claim.get('_diag_order', [])
                    if 0 <= idx < len(diag_order):
                        line[f'line_diagnosis_code{i}'] = diag_order[idx]
                except Exception:
                    pass

        # SV1-11: Emergency Indicator
        if len(elements) > 11:
            line['line_emergency_indicator'] = elements[11]

        # SV1-15: Family Planning Indicator
        if len(elements) > 15:
            line['line_family_planning_indicator'] = elements[15]

        # SV1-16: EPSDT Indicator
        if len(elements) > 16:
            line['line_epsdt_indicator'] = elements[16]

    def process_lin_segment(self, elements):
        """Process LIN (Item Identification) segment - Drug Information"""
        if not self.service_lines:
            return
        line = self.service_lines[-1]
        if len(elements) > 3:
            line['line_drug_identification_qualifier'] = elements[2] if len(elements) > 2 else ''
            line['line_drug_code'] = elements[3]

    def process_ctp_segment(self, elements):
        """Process CTP (Pricing Information) segment - Drug Quantity"""
        if not self.service_lines:
            return
        line = self.service_lines[-1]
        line.update({
            'line_class_of_trade_code': elements[1] if len(elements) > 1 else '',
            'line_price_identifier_code': elements[2] if len(elements) > 2 else '',
            'line_unit_price': elements[3] if len(elements) > 3 else '',
            'line_drug_quantity': elements[4] if len(elements) > 4 else '',
            'line_drug_unit_type': elements[5] if len(elements) > 5 else ''
        })

    def process_prv_segment(self, elements):
        """Process PRV (Provider Information) segment"""
        prov_type = elements[1] if len(elements) > 1 else ''
        reference_id_qualifier = elements[2] if len(elements) > 2 else ''
        taxonomy_code = elements[3] if len(elements) > 3 else ''
        
        if prov_type == 'BI':  # Billing Provider
            self.current_claim['billing_provider_taxonomy_code'] = taxonomy_code
        elif prov_type == 'AT':  # Attending Provider
            self.current_claim['attending_provider_taxonomy_code'] = taxonomy_code
        elif prov_type == 'RF':  # Referring Provider
            self.current_claim['referring_provider_taxonomy_code'] = taxonomy_code
        elif prov_type == 'OP':  # Operating Physician
            self.current_claim['operating_physician_taxonomy_code'] = taxonomy_code
        elif prov_type == 'PE':  # Performing Provider
            self.current_claim['performing_provider_taxonomy_code'] = taxonomy_code

    def process_cas_segment(self, elements, current_subscriber_level=None):
        """Process CAS (Claim Adjustment) segment - Enhanced for all contexts"""
        if len(elements) < 4:
            return
            
        adj_group = elements[1] if len(elements) > 1 else ''
        
        # Determine target based on context
        at_service_line = len(self.service_lines) > 0
        
        if at_service_line:
            target = self.service_lines[-1]
            prefix = 'line_adj'
        else:
            target = self.current_claim
            prefix = 'adj'
        
        # Find next available adjustment slot
        adj_num = 1
        while adj_num <= 6 and target.get(f'{prefix}{adj_num}_reason_code'):
            adj_num += 1
        
        # Parse up to 6 adjustments (reason code, amount, quantity triplets)
        adj_idx = 2
        while adj_idx < len(elements) - 1 and adj_num <= 6:
            reason = elements[adj_idx] if adj_idx < len(elements) else ''
            amount = elements[adj_idx + 1] if adj_idx + 1 < len(elements) else ''
            quantity = elements[adj_idx + 2] if adj_idx + 2 < len(elements) else ''
            
            if reason:
                target[f'{prefix}{adj_num}_group'] = adj_group
                target[f'{prefix}{adj_num}_reason_code'] = reason
                target[f'{prefix}{adj_num}_amount'] = amount
                target[f'{prefix}{adj_num}_quantity'] = quantity
                adj_num += 1
            adj_idx += 3

    def process_svd_segment(self, elements):
        """Process SVD (Service Line Adjudication Information) segment"""
        if not self.service_lines:
            return
        line = self.service_lines[-1]
        
        line.update({
            'line_adjudication_payer_identifier': elements[1] if len(elements) > 1 else '',
            'line_adjudication_paid_amount': elements[2] if len(elements) > 2 else ''
        })
        
        # Parse procedure code and modifiers
        if len(elements) > 3 and elements[3]:
            proc_info = elements[3].split('>')
            line['line_adjudication_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
            for i, mod in enumerate(proc_info[2:6], 1):
                if mod:
                    line[f'line_adjudication_procedure_modifier{i}'] = mod
        
        line.update({
            'line_adjudication_revenue_code': elements[4] if len(elements) > 4 else '',
            'line_adjudication_quantity': elements[5] if len(elements) > 5 else '',
            'line_adjudication_composite_unit': elements[6] if len(elements) > 6 else ''
        })

    def process_mia_segment(self, elements):
        """Process MIA (Medicare Inpatient Adjudication Information) segment"""
        # Map all MIA fields based on position
        mia_fields = {
            1: 'medicare_inpatient_covered_days',
            2: 'medicare_inpatient_lifetime_psychiatric_days',
            3: 'medicare_inpatient_claim_pps_capital_amount',
            4: 'medicare_inpatient_claim_pps_capital_fsp_drg_amount',
            5: 'medicare_inpatient_claim_pps_capital_hsp_drg_amount',
            6: 'medicare_inpatient_claim_pps_capital_dsh_drg_amount',
            7: 'medicare_inpatient_claim_pps_old_capital_hold_harmless_amount',
            8: 'medicare_inpatient_claim_pps_drg_amount',
            9: 'medicare_inpatient_claim_pps_drg_outlier_amount',
            10: 'medicare_inpatient_claim_indirect_teaching_amount',
            11: 'medicare_inpatient_claim_nonpayable_professional_component_amount',
            12: 'medicare_inpatient_claim_pps_capital_ime_amount',
            13: 'medicare_inpatient_claim_payment_amount',
            14: 'medicare_inpatient_drg_outlier_stay_count',
            15: 'medicare_inpatient_claim_pps_capital_outlier_amount',
            16: 'medicare_inpatient_claim_indirect_cost_center_amount',
            17: 'medicare_inpatient_claim_payment_remark_code1',
            18: 'medicare_inpatient_claim_payment_remark_code2',
            19: 'medicare_inpatient_claim_payment_remark_code3',
            20: 'medicare_inpatient_claim_payment_remark_code4',
            21: 'medicare_inpatient_claim_payment_remark_code5',
            22: 'medicare_inpatient_claim_disproportionate_share_amount'
        }
        
        for pos, field_name in mia_fields.items():
            if len(elements) > pos:
                self.current_claim[field_name] = elements[pos]

    def process_moa_segment(self, elements):
        """Process MOA (Medicare Outpatient Adjudication Information) segment"""
        moa_fields = {
            1: 'medicare_outpatient_reimbursement_rate',
            2: 'medicare_outpatient_hcpcs_payable_amount',
            3: 'medicare_outpatient_claim_payment_remark_code1',
            4: 'medicare_outpatient_claim_payment_remark_code2',
            5: 'medicare_outpatient_claim_payment_remark_code3',
            6: 'medicare_outpatient_claim_payment_remark_code4',
            7: 'medicare_outpatient_claim_payment_remark_code5',
            8: 'medicare_outpatient_esrd_payment_amount',
            9: 'medicare_outpatient_nonpayable_professional_component_amount'
        }
        
        for pos, field_name in moa_fields.items():
            if len(elements) > pos:
                self.current_claim[field_name] = elements[pos]

    def process_k3_segment(self, elements):
        """Process K3 (File Information) segment"""
        file_info = elements[1] if len(elements) > 1 else ''
        
        # Store up to 3 K3 segments
        for n in range(1, 4):
            if not self.current_claim.get(f'file_information{n}'):
                self.current_claim[f'file_information{n}'] = file_info
                break

    def process_trn_segment(self, elements):
        """Process TRN (Trace Number) segment"""
        trace_type = elements[1] if len(elements) > 1 else ''
        trace_number = elements[2] if len(elements) > 2 else ''
        trace_company = elements[3] if len(elements) > 3 else ''
        
        # Store up to 2 trace numbers
        for n in range(1, 3):
            if not self.current_claim.get(f'trace_type_code{n}'):
                self.current_claim[f'trace_type_code{n}'] = trace_type
                self.current_claim[f'trace_number{n}'] = trace_number
                self.current_claim[f'trace_originating_company_identifier{n}'] = trace_company
                break

    def process_cat_segment(self, elements):
        """Process CAT (Category of Service) segment"""
        self.current_claim['category_of_service_code'] = elements[1] if len(elements) > 1 else ''
        self.current_claim['category_of_service_description'] = elements[2] if len(elements) > 2 else ''

    def process_efi_segment(self, elements):
        """Process EFI (Electronic Format Identification) segment"""
        self.current_claim.update({
            'attachment_report_type_code': elements[1] if len(elements) > 1 else '',
            'attachment_transmission_code': elements[2] if len(elements) > 2 else '',
            'attachment_copies_required': elements[3] if len(elements) > 3 else '',
            'attachment_entity_identifier_code': elements[4] if len(elements) > 4 else '',
            'attachment_identification_code': elements[5] if len(elements) > 5 else '',
            'attachment_control_number': elements[6] if len(elements) > 6 else ''
        })

    def process_nx1_segment(self, elements):
        """Process NX1 (Property or Entity Identification) segment"""
        self.current_claim.update({
            'property_or_entity_identification_code': elements[1] if len(elements) > 1 else '',
            'property_or_entity_identification_value': elements[2] if len(elements) > 2 else ''
        })

    def process_bgn_segment(self, elements):
        """Process BGN (Beginning Segment) segment"""
        self.current_claim.update({
            'transaction_set_purpose_code_bgn': elements[1] if len(elements) > 1 else '',
            'reference_identification': elements[2] if len(elements) > 2 else '',
            'transaction_set_creation_date_bgn': self.parse_date(elements[3], 'D8') if len(elements) > 3 else '',
            'transaction_set_creation_time_bgn': elements[4] if len(elements) > 4 else ''
        })

    def process_pwk_segment(self, elements):
        """Process PWK (Paperwork) segment"""
        report_type = elements[1] if len(elements) > 1 else ''
        transmission_type = elements[2] if len(elements) > 2 else ''
        report_copies_required = elements[3] if len(elements) > 3 else ''
        entity_identifier_code = elements[4] if len(elements) > 4 else ''
        identification_code_qualifier = elements[5] if len(elements) > 5 else ''
        control_num = elements[6] if len(elements) > 6 else ''
        
        # Determine if this is claim level or line level
        at_service_line = len(self.service_lines) > 0
        
        if at_service_line:
            line = self.service_lines[-1]
            # Line level attachments
            for n in range(1, 4):
                if not line.get(f'line_attachment{n}_report_type_code'):
                    line.update({
                        f'line_attachment{n}_report_type_code': report_type,
                        f'line_attachment{n}_report_transmission_code': transmission_type,
                        f'line_attachment{n}_report_copies_required': report_copies_required,
                        f'line_attachment{n}_entity_identifier_code': entity_identifier_code,
                        f'line_attachment{n}_identification_code_qualifier': identification_code_qualifier,
                        f'line_attachment{n}_control_number': control_num
                    })
                    break
        else:
            # Claim level attachments
            for n in range(1, 4):
                if not self.current_claim.get(f'attachment{n}_report_type_code'):
                    self.current_claim.update({
                        f'attachment{n}_report_type_code': report_type,
                        f'attachment{n}_report_transmission_code': transmission_type,
                        f'attachment{n}_report_copies_required': report_copies_required,
                        f'attachment{n}_entity_identifier_code': entity_identifier_code,
                        f'attachment{n}_identification_code_qualifier': identification_code_qualifier,
                        f'attachment{n}_control_number': control_num
                    })
                    break

    def process_se_segment(self, elements):
        """Process SE (Transaction Set Trailer) segment"""
        # Save any remaining claim
        if self.current_claim:
            self.se_segment_count = elements[1] if len(elements) > 1 else ''
            self.se_transaction_control_number = elements[2] if len(elements) > 2 else ''
            self._save_current_claim()

        # Reset for next transaction
        self.reset_claim()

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

    def process_cur_segment(self, elements):
        """Process CUR (Currency Information) segment"""
        self.current_claim['currency_code'] = elements[1] if len(elements) > 1 else ''
        self.current_claim['exchange_rate'] = elements[2] if len(elements) > 2 else ''

    def process_qty_segment(self, elements):
        """Process QTY (Quantity Information) segment"""
        if len(elements) > 2:
            qty_qualifier = elements[1]
            qty_value = elements[2]
            qty_mapping = {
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
            field_name = qty_mapping.get(qty_qualifier, f'unknown_qty_{qty_qualifier}')
            if self.service_lines:
                self.service_lines[-1][f'line_qty_{field_name}'] = qty_value
            else:
                self.current_claim[f'qty_{field_name}'] = qty_value

    def process_plb_segment(self, elements):
        """Process PLB (Provider Level Adjustment) segment"""
        if len(elements) > 3:
            plb_record = {
                'provider_identifier': elements[1],
                'fiscal_period_date': self.parse_date(elements[2], 'D8'),
                'adjustments': []
            }
            idx = 3
            while idx < len(elements) - 1:
                if idx < len(elements):
                    comp = self.parse_composite_element(elements[idx]) if elements[idx] else {}
                    amt = elements[idx + 1] if idx + 1 < len(elements) else ''
                    if comp.get('value') and amt:
                        plb_record['adjustments'].append({
                            'qualifier': comp.get('qualifier', ''),
                            'identifier': comp.get('value', ''),
                            'amount': amt
                        })
                idx += 2
            # Store PLB info in claim
            if plb_record['adjustments']:
                total = sum(float(a['amount']) for a in plb_record['adjustments'] if a['amount'])
                self.current_claim['provider_level_adjustment_total'] = f"{total:.2f}"
                self.current_claim['provider_level_adjustment_count'] = str(len(plb_record['adjustments']))

    def process_rx1_segment(self, elements):
        """Process RX1 (Prescription Number) segment"""
        if self.service_lines:
            line = self.service_lines[-1]
            if len(elements) > 1:
                line['line_prescription_number'] = elements[1]

    def write_csv(self):
        """Write the parsed claims to CSV with comprehensive field organization"""
        fieldnames = [
            # === RECORD IDENTIFICATION ===
            'id', 'file_name', 'transaction_type', 'service_line_number',
            
            # === INTERCHANGE CONTROL (ISA/IEA) ===
            'isa_authorization_qualifier', 'isa_authorization_info', 'isa_security_qualifier', 'isa_security_info',
            'isa_sender_qualifier', 'isa_sender_id', 'isa_receiver_qualifier', 'isa_receiver_id',
            'isa_date', 'isa_time', 'isa_repetition_sep', 'isa_version', 'isa_control_number',
            'isa_ack_requested', 'isa_usage_indicator', 'isa_component_sep',
            'iea_functional_group_count', 'iea_interchange_control_number',
            
            # === FUNCTIONAL GROUP (GS/GE) ===
            'gs_functional_id', 'gs_sender_code', 'gs_receiver_code', 'gs_date', 'gs_time',
            'gs_group_control', 'gs_responsible_agency', 'gs_version',
            'ge_transaction_set_count', 'ge_group_control_number',
            
            # === TRANSACTION SET CONTROL (ST/SE) ===
            'transaction_identifier_code', 'transaction_control_number', 'implementation_convention_reference',
            'se_segment_count', 'se_transaction_control_number',
            
            # === TRANSACTION HEADER (BHT) ===
            'hierarchical_structure_code', 'transaction_set_purpose_code', 'originator_application_transaction_id',
            'transaction_set_creation_date', 'transaction_set_creation_time', 'claim_or_encounter_identifier',
            
            # === HIERARCHICAL LEVELS (HL) ===
            'billing_hl_id', 'billing_hl_parent_id', 'billing_hl_level_code', 'billing_hl_child_code',
            'subscriber_hl_id', 'subscriber_hl_parent_id', 'subscriber_hl_level_code', 'subscriber_hl_child_code',
            'patient_hl_id', 'patient_hl_parent_id', 'patient_hl_level_code', 'patient_hl_child_code',
            
            # === SUBMITTER/RECEIVER INFORMATION ===
            'submitter_entity_type', 'submitter_last_name', 'submitter_first_name', 'submitter_middle_name',
            'submitter_name_prefix', 'submitter_name_suffix', 'submitter_identification_type', 'submitter_identifier',
            'submitter_entity_relationship_code', 'submitter_entity_identifier_code',
            'receiver_entity_type', 'receiver_last_name', 'receiver_first_name', 'receiver_middle_name',
            'receiver_name_prefix', 'receiver_name_suffix', 'receiver_identification_type', 'receiver_identifier',
            'receiver_entity_relationship_code', 'receiver_entity_identifier_code',
            
            # === BILLING PROVIDER INFORMATION ===
            'billing_provider_entity_type', 'billing_provider_last_name', 'billing_provider_first_name', 'billing_provider_middle_name',
            'billing_provider_name_prefix', 'billing_provider_name_suffix', 'billing_provider_identification_type', 'billing_provider_identifier',
            'billing_provider_entity_relationship_code', 'billing_provider_entity_identifier_code',
            'billing_provider_tax_id', 'billing_provider_taxonomy_code',
            'billing_provider_address_line', 'billing_provider_address_line2', 'billing_provider_address_city',
            'billing_provider_address_state_code', 'billing_provider_address_zip_code', 'billing_provider_address_country_code',
            'billing_provider_information_contact_name', 'billing_provider_billing_contact_name',
            'billing_provider_contact1_name', 'billing_provider_contact1_contact_number1_type', 'billing_provider_contact1_contact_number1_number',
            'billing_provider_contact1_contact_number2_type', 'billing_provider_contact1_contact_number2_number',
            'billing_provider_contact1_contact_number3_type', 'billing_provider_contact1_contact_number3_number',
            'billing_provider_contact2_name',
            
            # === SUBSCRIBER INFORMATION ===
            'subscriber_payer_responsibility_sequence', 'subscriber_relationship_type', 'subscriber_group_or_policy_number',
            'subscriber_group_name', 'subscriber_insurance_type_code', 'subscriber_coordination_of_benefits_code',
            'subscriber_yes_no_condition_response_code', 'subscriber_employment_status_code', 'subscriber_claim_filing_indicator_code',
            'subscriber_claim_filing_indicator_code_oi', 'subscriber_claim_submission_reason_code',
            'subscriber_benefits_assignment_certification_indicator', 'subscriber_patient_signature_source_code',
            'subscriber_provider_agreement_code', 'subscriber_release_of_information_code',
            'subscriber_entity_type', 'subscriber_last_name', 'subscriber_first_name', 'subscriber_middle_name',
            'subscriber_name_prefix', 'subscriber_name_suffix', 'subscriber_identification_type', 'subscriber_identifier',
            'subscriber_entity_relationship_code', 'subscriber_entity_identifier_code',
            'subscriber_birth_date', 'subscriber_date_of_birth', 'subscriber_gender', 'subscriber_marital_status',
            'subscriber_race_ethnicity', 'subscriber_citizenship_status', 'subscriber_country_code',
            'subscriber_address_line', 'subscriber_address_line2', 'subscriber_address_city',
            'subscriber_address_state_code', 'subscriber_address_zip_code', 'subscriber_address_country_code',
            'subscriber_ssn', 'subscriber_date_of_death',
            
            # === SUBSCRIBER PAYER INFORMATION ===
            'subscriber_payer_entity_type', 'subscriber_payer_last_name', 'subscriber_payer_first_name', 'subscriber_payer_middle_name',
            'subscriber_payer_name_prefix', 'subscriber_payer_name_suffix', 'subscriber_payer_identification_type', 'subscriber_payer_identifier',
            'subscriber_payer_entity_relationship_code', 'subscriber_payer_entity_identifier_code',
            'subscriber_payer_address_line', 'subscriber_payer_address_line2', 'subscriber_payer_address_city',
            'subscriber_payer_address_state_code', 'subscriber_payer_address_zip_code', 'subscriber_payer_address_country_code',
            
            # === OTHER SUBSCRIBER INFORMATION ===
            'other_subscriber_claim_filing_indicator_code_oi', 'other_subscriber_claim_submission_reason_code',
            'other_subscriber_benefits_assignment_certification_indicator', 'other_subscriber_patient_signature_source_code',
            'other_subscriber_provider_agreement_code', 'other_subscriber_release_of_information_code',
            'other_subscriber_entity_type', 'other_subscriber_last_name', 'other_subscriber_first_name', 'other_subscriber_middle_name',
            'other_subscriber_name_prefix', 'other_subscriber_name_suffix', 'other_subscriber_identification_type', 'other_subscriber_identifier',
            'other_subscriber_entity_relationship_code', 'other_subscriber_entity_identifier_code',
            'other_subscriber_birth_date', 'other_subscriber_date_of_birth', 'other_subscriber_gender', 'other_subscriber_marital_status',
            'other_subscriber_race_ethnicity', 'other_subscriber_citizenship_status', 'other_subscriber_country_code',
            'other_subscriber_address_line', 'other_subscriber_address_line2', 'other_subscriber_address_city',
            'other_subscriber_address_state_code', 'other_subscriber_address_zip_code', 'other_subscriber_address_country_code',
            'other_subscriber_ssn',
            
            # === OTHER SUBSCRIBER PAYER INFORMATION ===
            'other_subscriber_payer_entity_type', 'other_subscriber_payer_last_name', 'other_subscriber_payer_first_name', 'other_subscriber_payer_middle_name',
            'other_subscriber_payer_name_prefix', 'other_subscriber_payer_name_suffix', 'other_subscriber_payer_identification_type', 'other_subscriber_payer_identifier',
            'other_subscriber_payer_entity_relationship_code', 'other_subscriber_payer_entity_identifier_code',
            'other_subscriber_payer_address_line', 'other_subscriber_payer_address_line2', 'other_subscriber_payer_address_city',
            'other_subscriber_payer_address_state_code', 'other_subscriber_payer_address_zip_code', 'other_subscriber_payer_address_country_code',
            
            # === PATIENT INFORMATION ===
            'patient_entity_type', 'patient_last_name', 'patient_first_name', 'patient_middle_name',
            'patient_name_prefix', 'patient_name_suffix', 'patient_identification_type', 'patient_identifier',
            'patient_entity_relationship_code', 'patient_entity_identifier_code',
            'patient_relationship_type', 'patient_location_code', 'patient_employment_status_code', 'patient_student_status_code',
            'date_time_format_qualifier', 'patient_death_date_time', 'unit_basis_measurement_code', 'patient_weight', 'pregnancy_indicator',
            'patient_birth_date', 'patient_date_of_birth', 'patient_gender', 'patient_marital_status',
            'patient_race_ethnicity', 'patient_citizenship_status', 'patient_country_code',
            'patient_address_line', 'patient_address_line2', 'patient_address_city',
            'patient_address_state_code', 'patient_address_zip_code', 'patient_address_country_code',
            'patient_ssn', 'patient_death_date', 'patient_date_of_death',
            
            # === PROVIDER INFORMATION ===
            'attending_provider_entity_type', 'attending_provider_last_name', 'attending_provider_first_name', 'attending_provider_middle_name',
            'attending_provider_name_prefix', 'attending_provider_name_suffix', 'attending_provider_identification_type', 'attending_provider_identifier',
            'attending_provider_entity_relationship_code', 'attending_provider_entity_identifier_code', 'attending_provider_taxonomy_code',
            'operating_physician_entity_type', 'operating_physician_last_name', 'operating_physician_first_name', 'operating_physician_middle_name',
            'operating_physician_name_prefix', 'operating_physician_name_suffix', 'operating_physician_identification_type', 'operating_physician_identifier',
            'operating_physician_entity_relationship_code', 'operating_physician_entity_identifier_code', 'operating_physician_taxonomy_code',
            'referring_provider_entity_type', 'referring_provider_last_name', 'referring_provider_first_name', 'referring_provider_middle_name',
            'referring_provider_name_prefix', 'referring_provider_name_suffix', 'referring_provider_identification_type', 'referring_provider_identifier',
            'referring_provider_entity_relationship_code', 'referring_provider_entity_identifier_code', 'referring_provider_taxonomy_code',
            'rendering_provider_entity_type', 'rendering_provider_last_name', 'rendering_provider_first_name', 'rendering_provider_middle_name',
            'rendering_provider_name_prefix', 'rendering_provider_name_suffix', 'rendering_provider_identification_type', 'rendering_provider_identifier',
            'rendering_provider_entity_relationship_code', 'rendering_provider_entity_identifier_code',
            'service_facility_entity_type', 'service_facility_last_name', 'service_facility_first_name', 'service_facility_middle_name',
            'service_facility_name_prefix', 'service_facility_name_suffix', 'service_facility_identification_type', 'service_facility_identifier',
            'service_facility_entity_relationship_code', 'service_facility_entity_identifier_code',
            
            # === CLAIM INFORMATION ===
            'claim_identifier', 'claim_charge_amount', 'claim_filing_indicator_code', 'non_covered_charge_amount',
            'facility_type_code', 'claim_frequency_code', 'bill_type_code', 'provider_signature_indicator',
            'medicare_assignment_code', 'benefits_assignment_certification', 'release_of_information_code',
            'patient_signature_source_code', 'related_causes_code1', 'related_causes_code2', 'related_causes_code3',
            'auto_accident_state_code_related', 'country_code_related', 'special_program_code', 'yes_no_condition_response_code',
            'level_of_service_code', 'yes_no_condition_response_code2', 'provider_agreement_code', 'claim_status_code',
            'claim_submission_reason_code', 'delay_reason_code', 'auto_accident_state_code', 'country_code_clm',
            
            # === INSTITUTIONAL CLAIM CODES ===
            'admission_type_code', 'admission_source_code', 'patient_status_code', 'nursing_home_residential_status_code',
            
            # === REFERENCE INFORMATION ===
            'medical_record_number', 'patient_account_number', 'original_reference_number', 'payer_claim_control_number',
            'billing_type', 'prior_authorization_number', 'predetermination_of_benefits_number', 'referral_number',
            'repriced_claim_number', 'adjusted_repriced_claim_number', 'claim_identifier_transmission_intermediary',
            'demonstration_project_identifier', 'care_plan_oversight_number', 'service_authorization_exception_code',
            'mammography_certification_number', 'clia_number', 'pro_approval_number', 'property_casualty_claim_number',
            'investigational_device_exemption_number', 'pharmacy_prescription_number', 'authorization_number',
            'health_insurance_policy_number', 'health_insurance_rating_account_number', 'plan_coverage_description',
            'policy_number', 'insurance_policy_number', 'secondary_coverage_certificate_number',
            'tax_id', 'federal_tax_id', 'state_license_number', 'provider_upin', 'provider_commercial_number',
            'location_number', 'state_industrial_accident_number', 'mutually_defined',
            
            # === DATE INFORMATION ===
            'statement_date_from', 'statement_date_to', 'admission_date_and_hour', 'discharge_hour',
            'received_date', 'onset_of_current_illness_date', 'initial_treatment_date', 'latest_visit_date',
            'acute_manifestation_date', 'accident_date', 'last_menstrual_period_date', 'last_xray_date',
            'disability_from_date', 'disability_to_date', 'certification_revision_date', 'certification_date',
            'begin_therapy_date', 'estimated_date_of_birth', 'most_recent_hemoglobin_date', 'most_recent_serum_creatinine_date',
            'onset_of_similar_illness_date', 'acute_manifestation_of_chronic_condition_date', 'certification_effective_date',
            'admission_date', 'discharge_date',
            
            # === DIAGNOSIS INFORMATION ===
            'principal_diag_code', 'admitting_diag_code', 'drg_code',
            'reason_for_visit_diag1_code', 'reason_for_visit_diag2_code', 'reason_for_visit_diag3_code',
            'external_cause_of_injury_diag1_code', 'external_cause_of_injury_diag2_code', 'external_cause_of_injury_diag3_code',
        ]
        
        # Add other diagnosis codes (1-25)
        for n in range(1, 26):
            fieldnames.extend([f'other_diag{n}_code', f'other_diag{n}_present_on_admission_indicator'])
        
        # Add procedure codes
        fieldnames.extend([
            'principal_procedure_code', 'principal_procedure_occurrence_date'
        ])
        for n in range(1, 7):
            fieldnames.extend([f'other_procedure{n}_code', f'other_procedure{n}_occurrence_date'])
        
        # Add occurrence codes
        for n in range(1, 7):
            fieldnames.extend([f'occurrence{n}_code', f'occurrence{n}_occurrence_date'])
        
        # Add condition codes
        for n in range(1, 6):
            fieldnames.append(f'condition{n}_code')
        
        # Add value codes
        for n in range(1, 7):
            fieldnames.extend([f'value_info{n}_code', f'value_info{n}_amount'])
        
        fieldnames.extend([
            # === CLAIM AMOUNTS ===
            'patient_amount_paid', 'estimated_amount_due', 'discount_amount', 'covered_actual_amount',
            'non_covered_estimated_amount', 'tax_amount', 'total_purchased_service_amount', 'postage_claimed_amount',
            'medicare_paid_amount_100', 'medicare_paid_amount_80', 'federal_medicare_payment_mandate_cat1',
            'federal_medicare_payment_mandate_cat2', 'federal_medicare_payment_mandate_cat3', 'federal_medicare_payment_mandate_cat4',
            'federal_medicare_payment_mandate_cat5', 'approved_amount', 'coverage_amount', 'sales_tax_amount',
            'miscellaneous_charges_amount', 'non_covered_charges_amount', 'other_subscriber_amount', 'allowed_amount',
            'total_approved_amount',
            
            # === CLAIM ADJUSTMENTS ===
        ])
        
        # Add claim adjustments (1-6)
        for n in range(1, 7):
            fieldnames.extend([f'adj{n}_group', f'adj{n}_reason_code', f'adj{n}_amount', f'adj{n}_quantity'])
        
        fieldnames.extend([
            # === MEDICARE INFORMATION ===
            'medicare_inpatient_covered_days', 'medicare_inpatient_lifetime_psychiatric_days', 'medicare_inpatient_claim_pps_capital_amount',
            'medicare_inpatient_claim_pps_capital_fsp_drg_amount', 'medicare_inpatient_claim_pps_capital_hsp_drg_amount',
            'medicare_inpatient_claim_pps_capital_dsh_drg_amount', 'medicare_inpatient_claim_pps_old_capital_hold_harmless_amount',
            'medicare_inpatient_claim_pps_drg_amount', 'medicare_inpatient_claim_pps_drg_outlier_amount',
            'medicare_inpatient_claim_indirect_teaching_amount', 'medicare_inpatient_claim_nonpayable_professional_component_amount',
            'medicare_inpatient_claim_pps_capital_ime_amount', 'medicare_inpatient_claim_payment_amount',
            'medicare_inpatient_drg_outlier_stay_count', 'medicare_inpatient_claim_pps_capital_outlier_amount',
            'medicare_inpatient_claim_indirect_cost_center_amount', 'medicare_inpatient_claim_disproportionate_share_amount',
        ])
        
        # Add Medicare inpatient remark codes
        for n in range(1, 6):
            fieldnames.append(f'medicare_inpatient_claim_payment_remark_code{n}')
        
        fieldnames.extend([
            'medicare_outpatient_reimbursement_rate', 'medicare_outpatient_hcpcs_payable_amount',
            'medicare_outpatient_esrd_payment_amount', 'medicare_outpatient_nonpayable_professional_component_amount',
        ])
        
        # Add Medicare outpatient remark codes
        for n in range(1, 6):
            fieldnames.append(f'medicare_outpatient_claim_payment_remark_code{n}')
        
        fieldnames.extend([
            # === ATTACHMENTS ===
            'attachment_report_type_code', 'attachment_transmission_code', 'attachment_copies_required',
            'attachment_entity_identifier_code', 'attachment_identification_code', 'attachment_control_number',
        ])
        
        # Add claim attachments (1-3)
        for n in range(1, 4):
            fieldnames.extend([
                f'attachment{n}_report_type_code', f'attachment{n}_report_transmission_code', f'attachment{n}_report_copies_required',
                f'attachment{n}_entity_identifier_code', f'attachment{n}_identification_code_qualifier', f'attachment{n}_control_number'
            ])
        
        fieldnames.extend([
            # === NOTES AND TRACES ===
            'claim_note_additional', 'billing_note', 'diagnosis_code_pointer_note',
        ])
        
        # Add claim notes (1-3)
        for n in range(1, 4):
            fieldnames.append(f'claim_note{n}')
        
        # Add trace numbers (1-2)
        for n in range(1, 3):
            fieldnames.extend([f'trace_type_code{n}', f'trace_number{n}', f'trace_originating_company_identifier{n}'])
        
        fieldnames.extend([
            # === FILE INFORMATION ===
        ])
        
        # Add file information (1-3)
        for n in range(1, 4):
            fieldnames.append(f'file_information{n}')
        
        fieldnames.extend([
            'category_of_service_code', 'category_of_service_description',
            'property_or_entity_identification_code', 'property_or_entity_identification_value',
            'transaction_set_purpose_code_bgn', 'reference_identification', 'transaction_set_creation_date_bgn', 'transaction_set_creation_time_bgn',
            
            # === SERVICE LINE INFORMATION ===
            'line_control_number', 'line_revenue_code', 'line_product_service_id_qualifier', 'line_procedure_code',
            'line_procedure_modifier1', 'line_procedure_modifier2', 'line_procedure_modifier3', 'line_procedure_modifier4',
            'line_charge_amount', 'line_unit_basis_measurement', 'line_service_unit_count', 'line_unit_rate',
            'line_non_covered_charge_amount', 'line_emergency_indicator',
            # Professional service line fields
            'line_procedure_code_qualifier', 'line_unit_type', 'line_unit_count', 'line_place_of_service',
            'line_diagnosis_pointer1', 'line_diagnosis_pointer2', 'line_diagnosis_pointer3', 'line_diagnosis_pointer4',
            'line_diagnosis_code1', 'line_diagnosis_code2', 'line_diagnosis_code3', 'line_diagnosis_code4',
            'line_multiple_procedure_coding_method', 'line_epsdt_indicator', 'line_family_planning_indicator',
            
            # === LINE DRUG INFORMATION ===
            'line_drug_identification_qualifier', 'line_drug_code', 'line_class_of_trade_code', 'line_price_identifier_code',
            'line_unit_price', 'line_drug_quantity', 'line_drug_unit_type',
            
            # === LINE DATES ===
            'line_service_date_from', 'line_service_date_to', 'prescription_date',
            
            # === LINE AMOUNTS ===
            'line_estimated_amount_due', 'line_discount_amount', 'line_tax_amount', 'line_postage_claimed_amount',
            'line_service_tax_amount', 'line_facility_tax_amount',
            
            # === LINE ADJUSTMENTS ===
        ])
        
        # Add line adjustments (1-6)
        for n in range(1, 7):
            fieldnames.extend([f'line_adj{n}_group', f'line_adj{n}_reason_code', f'line_adj{n}_amount', f'line_adj{n}_quantity'])
        
        fieldnames.extend([
            # === LINE ADJUDICATION ===
            'line_adjudication_payer_identifier', 'line_adjudication_paid_amount', 'line_adjudication_procedure_code',
            'line_adjudication_revenue_code', 'line_adjudication_quantity', 'line_adjudication_composite_unit',
        ])
        
        # Add line adjudication procedure modifiers
        for n in range(1, 5):
            fieldnames.append(f'line_adjudication_procedure_modifier{n}')
        
        fieldnames.extend([
            # === LINE REFERENCE INFORMATION ===
            'line_item_control_number',
            
            # === LINE ATTACHMENTS ===
        ])
        
        # Add line attachments (1-3)
        for n in range(1, 4):
            fieldnames.extend([
                f'line_attachment{n}_report_type_code', f'line_attachment{n}_report_transmission_code', f'line_attachment{n}_report_copies_required',
                f'line_attachment{n}_entity_identifier_code', f'line_attachment{n}_identification_code_qualifier', f'line_attachment{n}_control_number'
            ])
        
        # Write to CSV
        with open(self.output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for claim in self.claims:
                # Ensure all fields exist (set empty string for missing fields)
                row = {field: claim.get(field, '') for field in fieldnames}
                writer.writerow(row)

def main():
    # Check command line arguments
    if len(sys.argv) != 3:
        print("Usage: python parser_837i_fixed.py input_file.edi output_file.csv")
        sys.exit(1)
    
    input_file = sys.argv[1]
    output_file = sys.argv[2]
    
    print(f"Processing EDI file: {input_file}")
    
    # Create parser and process the file
    parser = EDI837Parser(input_file, output_file)
    
    try:
        parser.process_file()
        parser.write_csv()
        print(f"Successfully converted {len(parser.claims)} claims to CSV: {output_file}")
        if parser.errors:
            print(f"Warnings: {len(parser.errors)} validation issues (showing first 5):")
            for e in parser.errors[:5]:
                print("  -", e)
    except Exception as e:
        import traceback
        print(f"Error processing file: {str(e)}")
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
