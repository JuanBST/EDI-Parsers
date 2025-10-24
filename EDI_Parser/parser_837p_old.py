"""
EDI 837 Healthcare Claim to CSV Converter
Converts EDI 837 institutional claim files to CSV format
"""

import csv
import sys
import re
from datetime import datetime
from collections import defaultdict
from pathlib import Path
def parse_837p_file(input_file, output_file):
    """Parse an 837P EDI file and convert it to CSV. Returns True if successful."""
    try:
        parser = EDI837Parser(input_file, output_file)
        parser.process_file()
        parser.write_csv()
        return True
    except Exception as e:
        print(f"Error parsing 837P file: {e}")
        return False

class EDI837Parser:
    def __init__(self, input_file, output_file):
        self.input_file = input_file
        self.output_file = output_file
        self.current_claim = {}
        self.service_lines = []
        self.claims = []
        self.interchange_control_number = ''
        self.functional_group_control_number = ''
        self.current_loop_context = ''
        
        # Enhanced context tracking
        self.loop_context = {
            'current_hl_level': '',
            'current_subscriber_level': '',
            'current_entity_context': '',
            'entity_stack': []  # Stack to track nested entities
        }
        
        # Statistics tracking
        self.stats = {
            'total_segments': 0,
            'segment_counts': {},
            'claims_processed': 0,
            'service_lines_processed': 0,
            'warnings': [],
            'errors': []
        }
    
    def update_loop_context(self, segment_id, elements):
        """Enhanced context tracking that won't lose entity context between segments"""
        if segment_id == 'HL':
            if len(elements) > 3:
                self.loop_context['current_hl_level'] = elements[3]
                if self.loop_context['current_hl_level'] == '20':  # Billing Provider
                    self.loop_context['current_subscriber_level'] = 'billing'
                elif self.loop_context['current_hl_level'] == '22':  # Subscriber
                    self.loop_context['current_subscriber_level'] = 'subscriber'
                elif self.loop_context['current_hl_level'] == '23':  # Dependent
                    self.loop_context['current_subscriber_level'] = 'patient'
        
        elif segment_id == 'NM1':
            if len(elements) > 1:
                entity_code = elements[1]
                # Push current context to stack before changing
                if self.loop_context['current_entity_context']:
                    self.loop_context['entity_stack'].append(self.loop_context['current_entity_context'])
                
                self.loop_context['current_entity_context'] = entity_code
        
        elif segment_id in ['N3', 'N4']:
            # These segments should maintain the current entity context
            # Don't change entity context for address segments
            pass
        
        elif segment_id == 'SE':
            # Reset context at end of transaction
            self.loop_context = {
                'current_hl_level': '',
                'current_subscriber_level': '',
                'current_entity_context': '',
                'entity_stack': []
            }

    def get_current_context(self):
        """Helper method to get current context safely"""
        return {
            'hl_level': self.loop_context.get('current_hl_level', ''),
            'subscriber_level': self.loop_context.get('current_subscriber_level', ''),
            'entity_context': self.loop_context.get('current_entity_context', '')
        }
        
    def parse_segment(self, segment):
        """Parse a segment into its elements"""
        elements = segment.strip().split('*')
        return elements
    
    def reset_claim(self):
        """Reset current claim data with proper field initialization"""
        self.current_claim = defaultdict(str)
        self.service_lines = []
        
        # Initialize all diagnosis fields that might not get set
        diagnosis_fields = [
            'principal_diag_code', 'admitting_diag_code',
            'reason_for_visit_diag1_code', 'reason_for_visit_diag2_code', 'reason_for_visit_diag3_code',
            'external_cause_of_injury_diag1_code', 'external_cause_of_injury_diag2_code', 'external_cause_of_injury_diag3_code',
            'drg_code', 'treatment_code1', 'treatment_code2', 'treatment_code3'
        ]
        
        # Initialize other_diag fields (1-25)
        for i in range(1, 26):
            diagnosis_fields.extend([
                f'other_diag{i}_code',
                f'other_diag{i}_present_on_admission_indicator'
            ])
        
        # Initialize procedure fields
        procedure_fields = [
            'principal_procedure_code', 'principal_procedure_occurrence_date'
        ]
        for i in range(1, 7):
            procedure_fields.extend([
                f'other_procedure{i}_code',
                f'other_procedure{i}_occurrence_date'
            ])
        
        # Initialize occurrence fields
        for i in range(1, 7):
            procedure_fields.extend([
                f'occurrence{i}_code',
                f'occurrence{i}_occurrence_date'
            ])
        
        # Initialize condition and value fields
        for i in range(1, 7):
            procedure_fields.extend([
                f'condition{i}_code',
                f'value_info{i}_code',
                f'value_info{i}_amount'
            ])
        
        # Set all fields to empty string to ensure they exist
        all_fields = diagnosis_fields + procedure_fields
        for field in all_fields:
            self.current_claim[field] = ''
        
        # Initialize diagnosis order tracking
        self.current_claim['_diag_order'] = []
        
    def parse_date(self, date_str, format_code=None):
        """Enhanced date parsing with better edge case handling"""
        if not date_str or date_str == '' or date_str.isspace():
            return ''
        
        # Clean the input
        date_str = date_str.strip()
        
        try:
            # Handle CCYYMMDD format (most common)
            if format_code == 'D8' or (len(date_str) == 8 and date_str.isdigit()):
                year = date_str[0:4]
                month = date_str[4:6]
                day = date_str[6:8]
                
                # Validate date components
                if not (1900 <= int(year) <= 2099):
                    return date_str  # Return original if year invalid
                if not (1 <= int(month) <= 12):
                    return date_str  # Return original if month invalid
                if not (1 <= int(day) <= 31):
                    return date_str  # Return original if day invalid
                    
                return f"{year}-{month}-{day}"
            
            # Handle date ranges (RD8 format)
            elif format_code == 'RD8' and '-' in date_str:
                dates = date_str.split('-')
                if len(dates) == 2:
                    start_date = self.parse_date(dates[0], 'D8')
                    end_date = self.parse_date(dates[1], 'D8')
                    if start_date and end_date:
                        return f"{start_date} to {end_date}"
                return date_str
            
            # Handle CCYYMMDDHHMM format (date and time)
            elif format_code == 'DT':
                if len(date_str) >= 12 and date_str[:12].isdigit():
                    year = date_str[0:4]
                    month = date_str[4:6]
                    day = date_str[6:8]
                    hour = date_str[8:10]
                    minute = date_str[10:12]
                    
                    # Validate components
                    if (1900 <= int(year) <= 2099 and 1 <= int(month) <= 12 and 
                        1 <= int(day) <= 31 and 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                        return f"{year}-{month}-{day} {hour}:{minute}"
                elif len(date_str) >= 8 and date_str[:8].isdigit():
                    # If only date part provided, parse as date only
                    return self.parse_date(date_str[:8], 'D8')
                return date_str
            
            # Handle HHMM format (time only)
            elif format_code == 'TM' and len(date_str) == 4 and date_str.isdigit():
                hour = date_str[0:2]
                minute = date_str[2:4]
                if 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59:
                    return f"{hour}:{minute}"
                return date_str
            
            # Handle MMDDYY format (less common)
            elif len(date_str) == 6 and date_str.isdigit():
                month = date_str[0:2]
                day = date_str[2:4]
                year = date_str[4:6]
                # Assume 21st century for 2-digit years 00-29, 20th century for 30-99
                full_year = f"20{year}" if int(year) <= 29 else f"19{year}"
                
                if (1 <= int(month) <= 12 and 1 <= int(day) <= 31):
                    return f"{full_year}-{month}-{day}"
                return date_str
            
            # Handle already formatted dates (YYYY-MM-DD)
            elif len(date_str) == 10 and date_str[4] == '-' and date_str[7] == '-':
                parts = date_str.split('-')
                if (len(parts) == 3 and all(part.isdigit() for part in parts) and
                    1900 <= int(parts[0]) <= 2099 and 1 <= int(parts[1]) <= 12 and 1 <= int(parts[2]) <= 31):
                    return date_str  # Already in correct format
                return date_str
            
            # Handle other numeric formats by attempting to parse as YYYYMMDD
            elif date_str.isdigit() and len(date_str) >= 6:
                # Try different interpretations based on length
                if len(date_str) >= 8:
                    return self.parse_date(date_str[:8], 'D8')
                return date_str
        
        except (ValueError, IndexError) as e:
            # Log the parsing error but don't fail the entire process
            self.stats['warnings'].append(f"Date parsing error for '{date_str}' with format '{format_code}': {str(e)}")
            return date_str  # Return original string if parsing fails
        
        # If no format matched, return original
        return date_str
    
    def process_file(self):
        """Main processing function"""
        try:
            with open(self.input_file, 'r') as f:
                content = f.read()
        except FileNotFoundError:
            raise FileNotFoundError(f"Input file not found: {self.input_file}")
        except Exception as e:
            raise Exception(f"Error reading input file: {str(e)}")
        
        # Split into segments (handle both ~ and ~\n as delimiters)
        segments = content.replace('~\n', '~').split('~')
        
        current_hl_level = ''
        current_subscriber_level = ''
        current_entity_context = ''  # Track which entity we're processing addresses for
        diagnosis_counter = 1
        procedure_counter = 1
        line_counter = 0
        segment_count = 0
        
        for segment in segments:
            if not segment.strip():
                continue
            
            segment_count += 1
            try:
                elements = self.parse_segment(segment)
                if not elements or len(elements) == 0:
                    continue
                    
                segment_id = elements[0]
                
                # Update context tracking first
                self.update_loop_context(segment_id, elements)
                
                # Get current context for processing 
                context = self.get_current_context()
                current_hl_level = context['hl_level']
                current_subscriber_level = context['subscriber_level'] 
                current_entity_context = context['entity_context']
                
                # Basic segment validation
                if not segment_id or len(segment_id) < 2:
                    warning_msg = f"Invalid segment ID at position {segment_count}: {segment_id}"
                    print(f"Warning: {warning_msg}")
                    self.stats['warnings'].append(warning_msg)
                    continue
                
                # Track segment statistics
                self.stats['total_segments'] += 1
                self.stats['segment_counts'][segment_id] = self.stats['segment_counts'].get(segment_id, 0) + 1
            
                # Interchange header and control
                if segment_id == 'ISA':
                    if len(elements) > 13:
                        self.interchange_control_number = elements[13]
                        self.current_claim['interchange_control_number'] = elements[13]
                    if len(elements) > 9:
                        self.current_claim['interchange_date'] = elements[9]
                    if len(elements) > 10:
                        self.current_claim['interchange_time'] = elements[10]
                    if len(elements) > 6:
                        self.current_claim['interchange_sender_id'] = elements[6]
                    if len(elements) > 8:
                        self.current_claim['interchange_receiver_id'] = elements[8]
                
                elif segment_id == 'GS':
                    if len(elements) > 6:
                        self.functional_group_control_number = elements[6]
                        self.current_claim['functional_group_control_number'] = elements[6]
                    if len(elements) > 2:
                        self.current_claim['functional_group_sender_id'] = elements[2]
                    if len(elements) > 3:
                        self.current_claim['functional_group_receiver_id'] = elements[3]
                    if len(elements) > 4:
                        self.current_claim['functional_group_date'] = elements[4]
                    if len(elements) > 5:
                        self.current_claim['functional_group_time'] = elements[5]
                
                elif segment_id == 'GE':
                    # Functional Group Trailer - validate transaction count
                    if len(elements) > 1:
                        self.current_claim['functional_group_transaction_count'] = elements[1]
                    if len(elements) > 2:
                        control_number = elements[2]
                        self.current_claim['functional_group_trailer_control_number'] = control_number
                        # Validation: should match GS control number
                        if control_number != self.functional_group_control_number:
                            print(f"Warning: GE control number {control_number} doesn't match GS {self.functional_group_control_number}")
                
                elif segment_id == 'IEA':
                    # Interchange Control Trailer - validate functional group count  
                    if len(elements) > 1:
                        self.current_claim['interchange_functional_group_count'] = elements[1]
                    if len(elements) > 2:
                        control_number = elements[2]
                        self.current_claim['interchange_trailer_control_number'] = control_number
                        # Validation: should match ISA control number
                        if control_number != self.interchange_control_number:
                            print(f"Warning: IEA control number {control_number} doesn't match ISA {self.interchange_control_number}")
                
                # Transaction header info
                if segment_id == 'ST':
                    self.reset_claim()
                    self.current_claim['transaction_type'] = '837P'  # Professional
                    if len(elements) > 2:
                        self.current_claim['transaction_control_number'] = elements[2]
                
                elif segment_id == 'BHT':
                    if len(elements) > 3:
                        self.current_claim['originator_application_transaction_id'] = elements[3]
                    if len(elements) > 4:
                        date_time = elements[4]
                        if len(elements) > 5:
                            date_time += elements[5]
                        self.current_claim['transaction_creation_date_time'] = self.parse_date(date_time, 'DT')
                
                # Hierarchical Level
                elif segment_id == 'HL':
                    if len(elements) > 3:
                        current_hl_level = elements[3]
                        if current_hl_level == '20':  # Billing Provider
                            current_subscriber_level = 'billing'
                        elif current_hl_level == '22':  # Subscriber
                            current_subscriber_level = 'subscriber'
                        elif current_hl_level == '23':  # Dependent
                            current_subscriber_level = 'patient'
                
                # Name segments
                elif segment_id == 'NM1':
                    entity_code = elements[1] if len(elements) > 1 else ''
                    current_entity_context = entity_code  # Track current entity for address processing
                    
                    # Receiver (40) - Usually the payer/clearinghouse receiving the claim
                    if entity_code == '40':
                        self.current_claim['receiver_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['receiver_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['receiver_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['receiver_identification_type'] = elements[8]
                            self.current_claim['receiver_identifier'] = elements[9]
                    
                    # Submitter (41) - Entity submitting the claim (clearinghouse/billing service)
                    elif entity_code == '41':
                        self.current_claim['submitter_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['submitter_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['submitter_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['submitter_identification_type'] = elements[8]
                            self.current_claim['submitter_identifier'] = elements[9]
                    
                    # Billing Provider (85)
                    elif entity_code == '85':
                        self.current_claim['billing_provider_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        if len(elements) > 9:
                            self.current_claim['billing_provider_identification_type'] = elements[8]
                            self.current_claim['billing_provider_identifier'] = elements[9]
                    
                    # Subscriber (IL)
                    elif entity_code == 'IL':
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_last_name'] = elements[3] if len(elements) > 3 else ''
                            self.current_claim['subscriber_first_name'] = elements[4] if len(elements) > 4 else ''
                            self.current_claim['subscriber_middle_name'] = elements[5] if len(elements) > 5 else ''
                            if len(elements) > 9:
                                self.current_claim['subscriber_identification_type'] = elements[8]
                                self.current_claim['subscriber_identifier'] = elements[9]
                        else:  # Other subscriber
                            self.current_claim['other_subscriber_last_name'] = elements[3] if len(elements) > 3 else ''
                            self.current_claim['other_subscriber_first_name'] = elements[4] if len(elements) > 4 else ''
                            self.current_claim['other_subscriber_middle_name'] = elements[5] if len(elements) > 5 else ''
                            if len(elements) > 9:
                                self.current_claim['other_subscriber_identification_type'] = elements[8]
                                self.current_claim['other_subscriber_identifier'] = elements[9]
                    
                    # Patient (QC)
                    elif entity_code == 'QC':
                        self.current_claim['patient_last_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['patient_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['patient_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['patient_identification_type'] = elements[8]
                            self.current_claim['patient_identifier'] = elements[9]
                    
                    # Payer (PR)
                    elif entity_code == 'PR':
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_payer_name'] = elements[3] if len(elements) > 3 else ''
                            if len(elements) > 9:
                                self.current_claim['subscriber_payer_identification_type'] = elements[8]
                                self.current_claim['subscriber_payer_identifier'] = elements[9]
                        else:
                            self.current_claim['other_subscriber_payer_name'] = elements[3] if len(elements) > 3 else ''
                            if len(elements) > 9:
                                self.current_claim['other_subscriber_payer_identification_type'] = elements[8]
                                self.current_claim['other_subscriber_payer_identifier'] = elements[9]
                    
                    # Attending Provider (71)
                    elif entity_code == '71':
                        self.current_claim['attending_provider_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['attending_provider_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['attending_provider_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['attending_provider_identifier'] = elements[9]
                    
                    # Operating Physician (72)
                    elif entity_code == '72':
                        self.current_claim['operating_physician_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['operating_physician_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['operating_physician_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['operating_physician_identifier'] = elements[9]
                    
                    # Referring Provider (DN)
                    elif entity_code == 'DN':
                        self.current_claim['referring_provider_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['referring_provider_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['referring_provider_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['referring_provider_identifier'] = elements[9]
                    
                    # Rendering Provider (82)
                    elif entity_code == '82':
                        self.current_claim['rendering_provider_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['rendering_provider_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['rendering_provider_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['rendering_provider_identifier'] = elements[9]
                    
                    # Service Facility (77)
                    elif entity_code == '77':
                        self.current_claim['service_facility_name'] = elements[3] if len(elements) > 3 else ''
                        if len(elements) > 9:
                            self.current_claim['service_facility_identifier'] = elements[9]
                    
                    # Pay-To Provider (87)
                    elif entity_code == '87':
                        self.current_claim['pay_to_provider_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''
                        self.current_claim['pay_to_provider_first_name'] = elements[4] if len(elements) > 4 else ''
                        self.current_claim['pay_to_provider_middle_name'] = elements[5] if len(elements) > 5 else ''
                        if len(elements) > 9:
                            self.current_claim['pay_to_provider_identification_type'] = elements[8]
                            self.current_claim['pay_to_provider_identifier'] = elements[9]
                
                # Other Insurance Coverage Information
                elif segment_id == 'OI':
                    self.current_claim['benefits_assignment_certification_indicator'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['patient_signature_source_code'] = elements[2] if len(elements) > 2 else ''
                    self.current_claim['provider_agreement_code'] = elements[3] if len(elements) > 3 else ''
                    self.current_claim['provider_acceptance_assignment_code'] = elements[4] if len(elements) > 4 else ''
                    self.current_claim['insured_signature_source_code'] = elements[5] if len(elements) > 5 else ''
                    self.current_claim['provider_signature_source_code'] = elements[6] if len(elements) > 6 else ''
                
                # Address Line 1
                elif segment_id == 'N3':
                    if current_hl_level == '20':  # Billing Provider
                        self.current_claim['billing_provider_address_line'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['billing_provider_address_line2'] = elements[2] if len(elements) > 2 else ''
                    elif current_hl_level == '22':  # Subscriber
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_address_line'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['subscriber_address_line2'] = elements[2] if len(elements) > 2 else ''
                        else:
                            self.current_claim['other_subscriber_address_line'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['other_subscriber_address_line2'] = elements[2] if len(elements) > 2 else ''
                    elif current_hl_level == '23':  # Patient
                        self.current_claim['patient_address_line'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['patient_address_line2'] = elements[2] if len(elements) > 2 else ''
                    # Handle payer addresses based on entity context
                    elif current_entity_context == 'PR':  # Payer address
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_payer_address_line'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['subscriber_payer_address_line2'] = elements[2] if len(elements) > 2 else ''
                        else:
                            self.current_claim['other_subscriber_payer_address_line'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['other_subscriber_payer_address_line2'] = elements[2] if len(elements) > 2 else ''
                    # Handle service facility address
                    elif current_entity_context == '77':  # Service facility
                        self.current_claim['service_facility_address_line'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['service_facility_address_line2'] = elements[2] if len(elements) > 2 else ''
                
                # City, State, Zip
                elif segment_id == 'N4':
                    if current_hl_level == '20':  # Billing Provider
                        self.current_claim['billing_provider_address_city'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['billing_provider_address_state_code'] = elements[2] if len(elements) > 2 else ''
                        self.current_claim['billing_provider_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                    elif current_hl_level == '22':  # Subscriber
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_address_city'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['subscriber_address_state_code'] = elements[2] if len(elements) > 2 else ''
                            self.current_claim['subscriber_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                        else:
                            self.current_claim['other_subscriber_address_city'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['other_subscriber_address_state_code'] = elements[2] if len(elements) > 2 else ''
                            self.current_claim['other_subscriber_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                    elif current_hl_level == '23':  # Patient
                        self.current_claim['patient_address_city'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['patient_address_state_code'] = elements[2] if len(elements) > 2 else ''
                        self.current_claim['patient_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                    # Handle payer addresses based on entity context
                    elif current_entity_context == 'PR':  # Payer address
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_payer_address_city'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['subscriber_payer_address_state_code'] = elements[2] if len(elements) > 2 else ''
                            self.current_claim['subscriber_payer_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                        else:
                            self.current_claim['other_subscriber_payer_address_city'] = elements[1] if len(elements) > 1 else ''
                            self.current_claim['other_subscriber_payer_address_state_code'] = elements[2] if len(elements) > 2 else ''
                            self.current_claim['other_subscriber_payer_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                    # Handle service facility address
                    elif current_entity_context == '77':  # Service facility
                        self.current_claim['service_facility_address_city'] = elements[1] if len(elements) > 1 else ''
                        self.current_claim['service_facility_address_state_code'] = elements[2] if len(elements) > 2 else ''
                        self.current_claim['service_facility_address_zip_code'] = elements[3] if len(elements) > 3 else ''
                
                # Reference Numbers
                elif segment_id == 'REF':
                    ref_type = elements[1] if len(elements) > 1 else ''
                    ref_value = elements[2] if len(elements) > 2 else ''
                    
                    if ref_type == 'EI':  # Employer ID (Tax ID)
                        if current_hl_level == '20':
                            self.current_claim['billing_provider_tax_id'] = ref_value
                        elif current_hl_level == '22':
                            self.current_claim['subscriber_tax_id'] = ref_value
                    elif ref_type == 'EA':  # Medical Record Number
                        self.current_claim['medical_record_number'] = ref_value
                    elif ref_type == '9F':  # Referral Number
                        self.current_claim['referral_number'] = ref_value
                    elif ref_type == 'G1':  # Prior Authorization
                        self.current_claim['prior_authorization_number'] = ref_value
                    elif ref_type == 'F8':  # Payer Claim Control Number
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['payer_claim_control_number'] = ref_value
                        else:
                            self.current_claim['other_subscriber_payer_claim_control_number'] = ref_value
                    elif ref_type == 'D9':  # Clearinghouse Trace Number
                        self.current_claim['clearinghouse_trace_number'] = ref_value
                    elif ref_type == '9A':  # Repriced Reference Number
                        if self.service_lines:
                            self.service_lines[-1]['line_repriced_reference_number'] = ref_value
                        else:
                            self.current_claim['repriced_reference_number'] = ref_value
                    elif ref_type == '9C':  # Adjusted Repriced Reference Number
                        if self.service_lines:
                            self.service_lines[-1]['line_adjusted_repriced_reference_number'] = ref_value
                        else:
                            self.current_claim['adjusted_repriced_reference_number'] = ref_value
                    elif ref_type == 'P4':  # Demonstration Project ID
                        self.current_claim['demonstration_project_identifier'] = ref_value
                    elif ref_type == '6R':  # Line Item Control Number
                        if self.service_lines:
                            self.service_lines[-1]['line_control_number'] = ref_value
                    elif ref_type == '2U':  # Payer Identification Number  
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_payer_identification_number'] = ref_value
                        else:
                            self.current_claim['other_subscriber_payer_identification_number'] = ref_value
                    elif ref_type == '1L':  # Group or Policy Number
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_supplemental_id'] = ref_value
                        else:
                            self.current_claim['other_subscriber_supplemental_id'] = ref_value
                
                # Subscriber Information
                elif segment_id == 'SBR':
                    self.current_claim['subscriber_payer_responsibility_sequence'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['subscriber_relationship_type'] = elements[2] if len(elements) > 2 else ''
                    self.current_claim['subscriber_group_or_policy_number'] = elements[3] if len(elements) > 3 else ''
                    self.current_claim['subscriber_group_name'] = elements[4] if len(elements) > 4 else ''
                    self.current_claim['subscriber_claim_filing_indicator_code'] = elements[9] if len(elements) > 9 else ''
                
                # Demographics
                elif segment_id == 'DMG':
                    date_qualifier = elements[1] if len(elements) > 1 else ''
                    birth_date = elements[2] if len(elements) > 2 else ''
                    gender = elements[3] if len(elements) > 3 else ''
                    
                    if current_hl_level == '22':  # Subscriber
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_birth_date'] = self.parse_date(birth_date, 'D8')
                            self.current_claim['subscriber_gender'] = gender
                        else:
                            self.current_claim['other_subscriber_birth_date'] = self.parse_date(birth_date, 'D8')
                            self.current_claim['other_subscriber_gender'] = gender
                    elif current_hl_level == '23':  # Patient
                        self.current_claim['patient_birth_date'] = self.parse_date(birth_date, 'D8')
                        self.current_claim['patient_gender'] = gender
                    
                    # Death date might be in element 5
                    if len(elements) > 5 and elements[4] == 'D8':
                        death_date = elements[5]
                        if current_hl_level == '22':
                            self.current_claim['subscriber_death_date'] = self.parse_date(death_date, 'D8')
                        elif current_hl_level == '23':
                            self.current_claim['patient_death_date'] = self.parse_date(death_date, 'D8')
                
                # Patient Relationship
                elif segment_id == 'PAT':
                    if len(elements) > 1:
                        self.current_claim['patient_relationship_type'] = elements[1]
                    if len(elements) > 7:  # Death date
                        self.current_claim['patient_death_date'] = self.parse_date(elements[7], 'D8')
                    if len(elements) > 8:  # Weight
                        self.current_claim['patient_weight'] = elements[8]
                    if len(elements) > 9:  # Pregnancy
                        self.current_claim['patient_pregnancy_indicator'] = elements[9]
                
                # Claim Information
                elif segment_id == 'CLM':
                    self.current_claim['patient_control_number'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['charge_amount'] = elements[2] if len(elements) > 2 else ''
                    
                    # Parse Place of Service and Frequency codes from element 5
                    if len(elements) > 5:
                        facility_info = elements[5].split('>')
                        if len(facility_info) > 0:
                            self.current_claim['facility_code'] = facility_info[0]
                        if len(facility_info) > 2:
                            self.current_claim['frequency_type_code'] = facility_info[2]
                    
                    self.current_claim['assignment_participation_code'] = elements[7] if len(elements) > 7 else ''
                    self.current_claim['assignment_certification_indicator'] = elements[8] if len(elements) > 8 else ''
                    self.current_claim['release_of_information_code'] = elements[9] if len(elements) > 9 else ''
                    self.current_claim['delay_reason_code'] = elements[11] if len(elements) > 11 else ''
                
                # Date/Time Period
                elif segment_id == 'DTP':
                    date_type = elements[1] if len(elements) > 1 else ''
                    date_format = elements[2] if len(elements) > 2 else ''
                    date_value = elements[3] if len(elements) > 3 else ''
                    
                    if date_type == '096':  # Discharge Hour
                        self.current_claim['discharge_time'] = self.parse_date(date_value, date_format)
                    elif date_type == '434':  # Statement Dates
                        dates = self.parse_date(date_value, date_format)
                        if ' to ' in dates:
                            date_parts = dates.split(' to ')
                            self.current_claim['statement_date_from'] = date_parts[0]
                            self.current_claim['statement_date_to'] = date_parts[1]
                        else:
                            self.current_claim['statement_date_from'] = dates
                            self.current_claim['statement_date_to'] = dates
                    elif date_type == '435':  # Admission Date and Hour
                        self.current_claim['admission_date_and_hour'] = self.parse_date(date_value, date_format)
                    elif date_type == '472':  # Service Date
                        service_date = self.parse_date(date_value, date_format)
                        if self.service_lines:
                            if ' to ' in service_date:
                                date_parts = service_date.split(' to ')
                                self.service_lines[-1]['line_service_date_from'] = date_parts[0]
                                self.service_lines[-1]['line_service_date_to'] = date_parts[1]
                            else:
                                self.service_lines[-1]['line_service_date_from'] = service_date
                                self.service_lines[-1]['line_service_date_to'] = service_date
                    elif date_type == '573':  # Date Last Seen
                        if self.service_lines:
                            self.service_lines[-1]['line_date_last_seen'] = self.parse_date(date_value, date_format)
                    elif date_type == '431':  # Onset of current symptoms
                        self.current_claim['onset_of_current_symptoms_date'] = self.parse_date(date_value, date_format)
                    elif date_type == '454':  # Initial treatment date  
                        self.current_claim['initial_treatment_date'] = self.parse_date(date_value, date_format)
                    elif date_type == '304':  # Latest visit/consultation
                        self.current_claim['latest_visit_consultation_date'] = self.parse_date(date_value, date_format)
                    elif date_type == '453':  # Acute manifestation
                        self.current_claim['acute_manifestation_date'] = self.parse_date(date_value, date_format)
                    elif date_type == '439':  # Accident
                        self.current_claim['accident_date'] = self.parse_date(date_value, date_format)
                    elif date_type == '484':  # Last menstrual period
                        self.current_claim['last_menstrual_period_date'] = self.parse_date(date_value, date_format)
                
                # Institutional Claim Code
                elif segment_id == 'CL1':
                    self.current_claim['admission_type_code'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['admission_source_code'] = elements[2] if len(elements) > 2 else ''
                    self.current_claim['patient_status_code'] = elements[3] if len(elements) > 3 else ''
                
                # Patient Amount Paid
                elif segment_id == 'AMT':
                    amt_type = elements[1] if len(elements) > 1 else ''
                    amt_value = elements[2] if len(elements) > 2 else ''
                    
                    if amt_type == 'F5':  # Patient Responsibility Amount
                        self.current_claim['patient_responsibility_amount'] = amt_value
                    elif amt_type == 'EAF':  # Estimated Amount Due
                        if self.service_lines:
                            self.service_lines[-1]['line_estimated_amount_due'] = amt_value
                        else:
                            self.current_claim['estimated_amount_due'] = amt_value
                    elif amt_type == 'D':  # Discount Amount (Other subscriber paid amount)
                        if current_subscriber_level != 'subscriber':
                            self.current_claim['other_subscriber_payer_paid_amount'] = amt_value
                    elif amt_type == 'A8':  # Non-covered amount
                        if current_subscriber_level != 'subscriber':
                            self.current_claim['other_subscriber_non_covered_amount'] = amt_value
                    elif amt_type == 'DY':  # Remaining patient liability
                        if current_subscriber_level != 'subscriber':
                            self.current_claim['other_subscriber_remaining_patient_liability_amount'] = amt_value
                
                # Health Care Diagnosis Code
                elif segment_id == 'HI':
                    if '_diag_order' not in self.current_claim:
                        self.current_claim['_diag_order'] = []
                    if '_diag_order' not in self.current_claim:
                        self.current_claim['_diag_order'] = []
                    for i in range(1, len(elements)):
                        if elements[i]:
                            diag_info = elements[i].split('>')
                            if len(diag_info) > 1:
                                diag_type = diag_info[0]
                                diag_code = diag_info[1]

                                
                                # Principal Diagnosis
                                if diag_type in ['ABK', 'BK']:
                                    self.current_claim['principal_diag_code'] = diag_code
                                    if diag_code not in self.current_claim['_diag_order']:
                                        self.current_claim['_diag_order'].append(diag_code)
                                # Admitting Diagnosis
                                elif diag_type in ['ABJ', 'BJ']:
                                    self.current_claim['admitting_diag_code'] = diag_code
                                # Patient Reason for Visit
                                elif diag_type in ['ABN', 'APR', 'PR']:
                                    if not self.current_claim['reason_for_visit_diag1_code']:
                                        self.current_claim['reason_for_visit_diag1_code'] = diag_code
                                    elif not self.current_claim['reason_for_visit_diag2_code']:
                                        self.current_claim['reason_for_visit_diag2_code'] = diag_code
                                    elif not self.current_claim['reason_for_visit_diag3_code']:
                                        self.current_claim['reason_for_visit_diag3_code'] = diag_code
                                # External Cause of Injury
                                elif diag_type in ['ABQ', 'BQ']:
                                    if not self.current_claim['external_cause_of_injury_diag1_code']:
                                        self.current_claim['external_cause_of_injury_diag1_code'] = diag_code
                                    elif not self.current_claim['external_cause_of_injury_diag2_code']:
                                        self.current_claim['external_cause_of_injury_diag2_code'] = diag_code
                                    elif not self.current_claim['external_cause_of_injury_diag3_code']:
                                        self.current_claim['external_cause_of_injury_diag3_code'] = diag_code
                                # DRG Code
                                elif diag_type == 'DR':
                                    self.current_claim['drg_code'] = diag_code
                                # Treatment Code
                                elif diag_type in ['ABB', 'BB']:
                                    if not self.current_claim['treatment_code1']:
                                        self.current_claim['treatment_code1'] = diag_code
                                    elif not self.current_claim['treatment_code2']:
                                        self.current_claim['treatment_code2'] = diag_code
                                    elif not self.current_claim['treatment_code3']:
                                        self.current_claim['treatment_code3'] = diag_code

                                # Other Diagnoses (collect up to 25 codes)
                                elif diag_type in ['ABF', 'BF']:
                                    # Try to pull POA from common positions; fall back to blank
                                    poa_indicator = 'Y' if len(diag_info) > 10 and diag_info[10] == 'Y' else (diag_info[2] if len(diag_info) > 2 and diag_info[2] in ['Y','N','U','W','1'] else '')
                                    # Fill next available other_diagN slot (1..25)
                                    for n in range(1, 26):
                                        code_key = f"other_diag{n}_code" if n > 1 else "other_diag1_code"
                                        poa_key = f"other_diag{n}_present_on_admission_indicator" if n > 1 else "other_diag1_present_on_admission_indicator"
                                        if not self.current_claim.get(code_key, ''):
                                            self.current_claim[code_key] = diag_code
                                            if diag_code and (diag_code not in self.current_claim['_diag_order']):
                                                self.current_claim['_diag_order'].append(diag_code)
                                            if poa_key in self.current_claim:
                                                self.current_claim[poa_key] = poa_indicator
                                            break
                                # Procedures
                                elif diag_type in ['BBQ', 'BQ', 'BR']:
                                    proc_code = diag_code
                                    proc_date = ''
                                    if len(diag_info) > 3:
                                        proc_date = self.parse_date(diag_info[3], diag_info[2])
                                    
                                    if diag_type == 'BBQ':  # Principal Procedure
                                        self.current_claim['principal_procedure_code'] = proc_code
                                        self.current_claim['principal_procedure_occurrence_date'] = proc_date
                                    else:  # Other Procedures
                                        if not self.current_claim['other_procedure1_code']:
                                            self.current_claim['other_procedure1_code'] = proc_code
                                            self.current_claim['other_procedure1_occurrence_date'] = proc_date
                                        elif not self.current_claim['other_procedure2_code']:
                                            self.current_claim['other_procedure2_code'] = proc_code
                                            self.current_claim['other_procedure2_occurrence_date'] = proc_date
                                        elif not self.current_claim['other_procedure3_code']:
                                            self.current_claim['other_procedure3_code'] = proc_code
                                            self.current_claim['other_procedure3_occurrence_date'] = proc_date
                                        elif not self.current_claim['other_procedure4_code']:
                                            self.current_claim['other_procedure4_code'] = proc_code
                                            self.current_claim['other_procedure4_occurrence_date'] = proc_date
                                        elif not self.current_claim['other_procedure5_code']:
                                            self.current_claim['other_procedure5_code'] = proc_code
                                            self.current_claim['other_procedure5_occurrence_date'] = proc_date
                                        elif not self.current_claim['other_procedure6_code']:
                                            self.current_claim['other_procedure6_code'] = proc_code
                                            self.current_claim['other_procedure6_occurrence_date'] = proc_date
                                # Occurrences
                                elif diag_type in ['BH']:
                                    occ_code = diag_code
                                    occ_date = ''
                                    if len(diag_info) > 3:
                                        occ_date = self.parse_date(diag_info[3], diag_info[2])
                                    
                                    if not self.current_claim['occurrence1_code']:
                                        self.current_claim['occurrence1_code'] = occ_code
                                        self.current_claim['occurrence1_occurrence_date'] = occ_date
                                    elif not self.current_claim['occurrence2_code']:
                                        self.current_claim['occurrence2_code'] = occ_code
                                        self.current_claim['occurrence2_occurrence_date'] = occ_date
                                    elif not self.current_claim['occurrence3_code']:
                                        self.current_claim['occurrence3_code'] = occ_code
                                        self.current_claim['occurrence3_occurrence_date'] = occ_date
                                    elif not self.current_claim['occurrence4_code']:
                                        self.current_claim['occurrence4_code'] = occ_code
                                        self.current_claim['occurrence4_occurrence_date'] = occ_date
                                    elif not self.current_claim['occurrence5_code']:
                                        self.current_claim['occurrence5_code'] = occ_code
                                        self.current_claim['occurrence5_occurrence_date'] = occ_date
                                    elif not self.current_claim['occurrence6_code']:
                                        self.current_claim['occurrence6_code'] = occ_code
                                        self.current_claim['occurrence6_occurrence_date'] = occ_date
                                # Conditions
                                elif diag_type == 'BG':
                                    if not self.current_claim['condition1_code']:
                                        self.current_claim['condition1_code'] = diag_code
                                    elif not self.current_claim['condition2_code']:
                                        self.current_claim['condition2_code'] = diag_code
                                    elif not self.current_claim['condition3_code']:
                                        self.current_claim['condition3_code'] = diag_code
                                    elif not self.current_claim['condition4_code']:
                                        self.current_claim['condition4_code'] = diag_code
                                    elif not self.current_claim['condition5_code']:
                                        self.current_claim['condition6_code'] = diag_code
                                # Value Codes
                                elif diag_type == 'BE':
                                    val_code = diag_code
                                    val_amount = diag_info[4] if len(diag_info) > 4 else ''
                                    
                                    if not self.current_claim['value_info1_code']:
                                        self.current_claim['value_info1_code'] = val_code
                                        self.current_claim['value_info1_amount'] = val_amount
                                    elif not self.current_claim['value_info2_code']:
                                        self.current_claim['value_info2_code'] = val_code
                                        self.current_claim['value_info2_amount'] = val_amount
                                    elif not self.current_claim['value_info3_code']:
                                        self.current_claim['value_info3_code'] = val_code
                                        self.current_claim['value_info3_amount'] = val_amount
                                    elif not self.current_claim['value_info4_code']:
                                        self.current_claim['value_info4_code'] = val_code
                                        self.current_claim['value_info4_amount'] = val_amount
                                    elif not self.current_claim['value_info5_code']:
                                        self.current_claim['value_info5_code'] = val_code
                                        self.current_claim['value_info5_amount'] = val_amount
                                    elif not self.current_claim['value_info6_code']:
                                        self.current_claim['value_info6_code'] = val_code
                                        self.current_claim['value_info6_amount'] = val_amount
                
                # Note/Special Instruction
                elif segment_id == 'NTE':
                    note_type = elements[1] if len(elements) > 1 else ''
                    note_text = elements[2] if len(elements) > 2 else ''
                    
                    if note_type == 'ADD':
                        self.current_claim['note'] = note_text
                    elif note_type == 'PMT':
                        self.current_claim['billing_note'] = note_text
                
                # Service Line
                elif segment_id == 'LX':
                    # Start a new service line
                    line_num = elements[1] if len(elements) > 1 else ''
                    service_line = {'line_control_number': line_num}
                    self.service_lines.append(service_line)
                    line_counter += 1
                
                # Institutional Service Line
                elif segment_id == 'SV2':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        
                        # Revenue Code
                        line['line_revenue_code_code'] = elements[1] if len(elements) > 1 else ''
                        
                        # Parse procedure codes and modifiers
                        if len(elements) > 2 and elements[2]:
                            proc_info = elements[2].split('>')
                            if len(proc_info) > 0:
                                line['line_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
                                line['line_procedure_modifier1_code'] = proc_info[2] if len(proc_info) > 2 else ''
                                line['line_procedure_modifier2_code'] = proc_info[3] if len(proc_info) > 3 else ''
                                line['line_procedure_modifier3_code'] = proc_info[4] if len(proc_info) > 4 else ''
                                line['line_procedure_modifier4_code'] = proc_info[5] if len(proc_info) > 5 else ''
                        
                        # Charge Amount
                        line['line_charge_amount'] = elements[3] if len(elements) > 3 else ''
                        
                        # Units
                        line['line_unit_type'] = elements[4] if len(elements) > 4 else ''
                        line['line_unit_count'] = elements[5] if len(elements) > 5 else ''
                        
                        # Non-covered amount
                        line['line_non_covered_amount'] = elements[7] if len(elements) > 7 else ''
                
                # Service Line Adjudication Information
                elif segment_id == 'SVD':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        
                        # Payer identifier
                        line['line_payer_identifier'] = elements[1] if len(elements) > 1 else ''
                        
                        # Paid amount
                        line['line_paid_amount'] = elements[2] if len(elements) > 2 else ''
                        
                        # Parse adjudicated procedure codes and modifiers
                        if len(elements) > 3 and elements[3]:
                            proc_info = elements[3].split('>')
                            if len(proc_info) > 0:
                                line['line_adjudicated_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
                                line['line_adjudicated_modifier1'] = proc_info[2] if len(proc_info) > 2 else ''
                                line['line_adjudicated_modifier2'] = proc_info[3] if len(proc_info) > 3 else ''
                                line['line_adjudicated_modifier3'] = proc_info[4] if len(proc_info) > 4 else ''
                                line['line_adjudicated_modifier4'] = proc_info[5] if len(proc_info) > 5 else ''
                        
                        # Units paid
                        line['line_units_paid'] = elements[5] if len(elements) > 5 else ''
                        
                        # Revenue code (sometimes in element 6)
                        line['line_adjudicated_revenue_code'] = elements[6] if len(elements) > 6 else ''
                
                # Drug Information
                elif segment_id == 'LIN':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        if len(elements) > 3:
                            line['line_drug_code'] = elements[3]
                
                # Drug Quantity
                elif segment_id == 'CTP':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        if len(elements) > 4:
                            line['line_drug_quantity'] = elements[4]
                        if len(elements) > 5:
                            line['line_drug_unit_type'] = elements[5]
                
                # Prescription Number
                elif segment_id == 'RX1':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        if len(elements) > 1:
                            line['line_prescription_number'] = elements[1]
                
                # Provider Taxonomy Code
                elif segment_id == 'PRV':
                    prov_type = elements[1] if len(elements) > 1 else ''
                    taxonomy_code = elements[3] if len(elements) > 3 else ''
                    
                    if prov_type == 'BI':  # Billing Provider
                        self.current_claim['billing_provider_provider_taxonomy_code'] = taxonomy_code
                    elif prov_type == 'AT':  # Attending Provider
                        self.current_claim['attending_provider_provider_taxonomy_code'] = taxonomy_code
                
                # Provider Contact Information
                elif segment_id == 'PER':
                    if current_hl_level == '20':  # Billing Provider
                        contact_name = elements[2] if len(elements) > 2 else ''
                        
                        if not self.current_claim['billing_provider_contact1_name']:
                            self.current_claim['billing_provider_contact1_name'] = contact_name
                            
                            # Process up to 2 contact numbers for contact 1
                            contact_idx = 3
                            contact_num = 1
                            while contact_idx < len(elements) and contact_num <= 2:
                                contact_type = elements[contact_idx] if contact_idx < len(elements) else ''
                                contact_value = elements[contact_idx + 1] if contact_idx + 1 < len(elements) else ''
                                
                                if contact_type and contact_value:
                                    if contact_num == 1:
                                        self.current_claim['billing_provider_contact1_contact_number1_type'] = contact_type
                                        self.current_claim['billing_provider_contact1_contact_number1_number'] = contact_value
                                    else:
                                        self.current_claim['billing_provider_contact1_contact_number2_type'] = contact_type
                                        self.current_claim['billing_provider_contact1_contact_number2_number'] = contact_value
                                    
                                    contact_num += 1
                                contact_idx += 2
                        
                        elif not self.current_claim['billing_provider_contact2_name']:
                            self.current_claim['billing_provider_contact2_name'] = contact_name
                            
                            # Process up to 2 contact numbers for contact 2
                            contact_idx = 3
                            contact_num = 1
                            while contact_idx < len(elements) and contact_num <= 2:
                                contact_type = elements[contact_idx] if contact_idx < len(elements) else ''
                                contact_value = elements[contact_idx + 1] if contact_idx + 1 < len(elements) else ''
                                
                                if contact_type and contact_value:
                                    if contact_num == 1:
                                        self.current_claim['billing_provider_contact2_contact_number1_type'] = contact_type
                                        self.current_claim['billing_provider_contact2_contact_number1_number'] = contact_value
                                    else:
                                        self.current_claim['billing_provider_contact2_contact_number2_type'] = contact_type
                                        self.current_claim['billing_provider_contact2_contact_number2_number'] = contact_value
                                    
                                    contact_num += 1
                                contact_idx += 2
                
                # Claim Adjustment
                elif segment_id == 'CAS':
                    adj_group = elements[1] if len(elements) > 1 else ''
                    
                    # Determine if this is claim-level or line-level adjustment
                    if self.service_lines:
                        # Line-level adjustments
                        line = self.service_lines[-1]
                        adj_idx = 2
                        adj_num = 1
                        while adj_idx < len(elements) and adj_num <= 3:
                            reason = elements[adj_idx] if adj_idx < len(elements) else ''
                            amount = elements[adj_idx + 1] if adj_idx + 1 < len(elements) else ''
                            quantity = elements[adj_idx + 2] if adj_idx + 2 < len(elements) else ''
                            
                            if adj_num == 1:
                                line[f'line_adjustment1_group'] = adj_group
                                line[f'line_adjustment1_reason_code'] = reason
                                line[f'line_adjustment1_amount'] = amount
                                line[f'line_adjustment1_quantity'] = quantity
                            elif adj_num == 2:
                                line[f'line_adjustment2_group'] = adj_group
                                line[f'line_adjustment2_reason_code'] = reason
                                line[f'line_adjustment2_amount'] = amount
                                line[f'line_adjustment2_quantity'] = quantity
                            elif adj_num == 3:
                                line[f'line_adjustment3_group'] = adj_group
                                line[f'line_adjustment3_reason_code'] = reason
                                line[f'line_adjustment3_amount'] = amount
                                line[f'line_adjustment3_quantity'] = quantity
                            
                            adj_num += 1
                            adj_idx += 3
                    
                    elif current_subscriber_level != 'subscriber':
                        # Other subscriber adjustments
                        adj_idx = 2
                        adj_num = 1
                        while adj_idx < len(elements) and adj_num <= 3:
                            reason = elements[adj_idx] if adj_idx < len(elements) else ''
                            amount = elements[adj_idx + 1] if adj_idx + 1 < len(elements) else ''
                            quantity = elements[adj_idx + 2] if adj_idx + 2 < len(elements) else ''
                            
                            if adj_num == 1:
                                self.current_claim['other_subscriber_adjustment1_group'] = adj_group
                                self.current_claim['other_subscriber_adjustment1_reason_code'] = reason
                                self.current_claim['other_subscriber_adjustment1_amount'] = amount
                                self.current_claim['other_subscriber_adjustment1_quantity'] = quantity
                            elif adj_num == 2:
                                self.current_claim['other_subscriber_adjustment2_group'] = adj_group
                                self.current_claim['other_subscriber_adjustment2_reason_code'] = reason
                                self.current_claim['other_subscriber_adjustment2_amount'] = amount
                                self.current_claim['other_subscriber_adjustment2_quantity'] = quantity
                            elif adj_num == 3:
                                self.current_claim['other_subscriber_adjustment3_group'] = adj_group
                                self.current_claim['other_subscriber_adjustment3_reason_code'] = reason
                                self.current_claim['other_subscriber_adjustment3_amount'] = amount
                                self.current_claim['other_subscriber_adjustment3_quantity'] = quantity
                            
                            adj_num += 1
                            adj_idx += 3
                    
                    else:
                        # Primary subscriber claim-level adjustments  
                        adj_idx = 2
                        adj_num = 1
                        while adj_idx < len(elements) and adj_num <= 3:
                            reason = elements[adj_idx] if adj_idx < len(elements) else ''
                            amount = elements[adj_idx + 1] if adj_idx + 1 < len(elements) else ''
                            quantity = elements[adj_idx + 2] if adj_idx + 2 < len(elements) else ''
                            
                            if adj_num == 1:
                                self.current_claim['claim_adjustment1_group'] = adj_group
                                self.current_claim['claim_adjustment1_reason_code'] = reason
                                self.current_claim['claim_adjustment1_amount'] = amount
                                self.current_claim['claim_adjustment1_quantity'] = quantity
                            elif adj_num == 2:
                                self.current_claim['claim_adjustment2_group'] = adj_group
                                self.current_claim['claim_adjustment2_reason_code'] = reason
                                self.current_claim['claim_adjustment2_amount'] = amount
                                self.current_claim['claim_adjustment2_quantity'] = quantity
                            elif adj_num == 3:
                                self.current_claim['claim_adjustment3_group'] = adj_group
                                self.current_claim['claim_adjustment3_reason_code'] = reason
                                self.current_claim['claim_adjustment3_amount'] = amount
                                self.current_claim['claim_adjustment3_quantity'] = quantity
                            
                            adj_num += 1
                            adj_idx += 3
                
                # Attachment Control Numbers
                elif segment_id == 'PWK':
                    report_type = elements[1] if len(elements) > 1 else ''
                    transmission_type = elements[2] if len(elements) > 2 else ''
                    control_num = elements[5] if len(elements) > 5 else ''
                    
                    # Claim level attachments
                    if not self.service_lines:
                        if not self.current_claim['attachment1_report_type_code']:
                            self.current_claim['attachment1_report_type_code'] = report_type
                            self.current_claim['attachment1_report_transmission_code'] = transmission_type
                            self.current_claim['attachment1_control_number'] = control_num
                        elif not self.current_claim['attachment2_report_type_code']:
                            self.current_claim['attachment2_report_type_code'] = report_type
                            self.current_claim['attachment2_report_transmission_code'] = transmission_type
                            self.current_claim['attachment2_control_number'] = control_num
                        elif not self.current_claim['attachment3_report_type_code']:
                            self.current_claim['attachment3_report_type_code'] = report_type
                            self.current_claim['attachment3_report_transmission_code'] = transmission_type
                            self.current_claim['attachment3_control_number'] = control_num
                    # Line level attachments
                    else:
                        line = self.service_lines[-1]
                        if 'line_attachment1_report_type_code' not in line:
                            line['line_attachment1_report_type_code'] = report_type
                            line['line_attachment1_report_transmission_code'] = transmission_type
                            line['line_attachment1_control_number'] = control_num
                        elif 'line_attachment2_report_type_code' not in line:
                            line['line_attachment2_report_type_code'] = report_type
                            line['line_attachment2_report_transmission_code'] = transmission_type
                            line['line_attachment2_control_number'] = control_num
                
                # End of transaction
                # Professional Service Line (SV1) - 2400
                elif segment_id == 'SV1':
                    if self.service_lines:
                        line = self.service_lines[-1]
                        # SV1-01: C003 Composite Medical Procedure Identifier: HC>proc>mod1>mod2>mod3>mod4
                        c003 = elements[1] if len(elements) > 1 else ''
                        if c003:
                            parts = c003.split('>')
                            # parts[0] qualifier (e.g., HC), parts[1] code, then modifiers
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
                        # SV1-07: Diagnosis Pointers (1Ã¢â‚¬"4), referencing HI order (1-based)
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

                elif segment_id == 'SE':
                    # Save the claim with all service lines
                    if self.current_claim:
                        # Generate a unique ID
                        self.current_claim['id'] = f"CLM_{len(self.claims) + 1:06d}"
                        
                        # Set filename (you may want to adjust this)
                        self.current_claim['file_name'] = Path(self.input_file).name
                        # Back-fill patient_* from subscriber_* when subscriber is the patient (SBR02 == '18')
                        if (self.current_claim.get('subscriber_relationship_type') == '18' and
                            not self.current_claim.get('patient_last_name')):
                            mapping = [
                                ('subscriber_last_name', 'patient_last_name'),
                                ('subscriber_first_name', 'patient_first_name'),
                                ('subscriber_middle_name', 'patient_middle_name'),
                                ('subscriber_birth_date', 'patient_birth_date'),
                                ('subscriber_gender', 'patient_gender'),
                                ('subscriber_address_line', 'patient_address_line'),
                                ('subscriber_address_line2', 'patient_address_line2'),
                                ('subscriber_address_city', 'patient_address_city'),
                                ('subscriber_address_state_code', 'patient_address_state_code'),
                                ('subscriber_address_zip_code', 'patient_address_zip_code'),
                            ]
                            for src_k, dst_k in mapping:
                                if self.current_claim.get(src_k) and not self.current_claim.get(dst_k):
                                    self.current_claim[dst_k] = self.current_claim[src_k]

                        
                        # If there are service lines, create a record for each
                        if self.service_lines:
                            for line in self.service_lines:
                                claim_copy = self.current_claim.copy()
                                # Add line-specific fields
                                for key, value in line.items():
                                    claim_copy[key] = value
                                self.claims.append(claim_copy)
                                self.stats['service_lines_processed'] += 1
                        else:
                            # No service lines, just add the claim header
                            self.claims.append(self.current_claim)
                        
                        self.stats['claims_processed'] += 1
                    
                    # Reset for next transaction
                    self.reset_claim()
                    diagnosis_counter = 1
                    procedure_counter = 1
                    line_counter = 0
                    
            except Exception as e:
                error_msg = f"Error processing segment {segment_count} '{segment[:50]}...': {str(e)}"
                print(f"Warning: {error_msg}")
                self.stats['errors'].append(error_msg)
                continue
        
        print(f"Processed {segment_count} segments, generated {len(self.claims)} claim records")
        self.print_statistics()
    
    def print_statistics(self):
        """Print detailed parsing statistics"""
        print("\n" + "="*50)
        print("PARSING STATISTICS")
        print("="*50)
        print(f"Total Segments Processed: {self.stats['total_segments']}")
        print(f"Claims Generated: {len(self.claims)}")
        print(f"Service Lines Processed: {self.stats['service_lines_processed']}")
        print(f"Warnings: {len(self.stats['warnings'])}")
        print(f"Errors: {len(self.stats['errors'])}")
        
        print("\nSegment Breakdown:")
        for segment_id, count in sorted(self.stats['segment_counts'].items()):
            print(f"  {segment_id}: {count}")
        
        # Expected vs actual validation
        expected_transactions = self.stats['segment_counts'].get('ST', 0)
        if expected_transactions != self.stats['claims_processed']:
            print(f"\nÃƒÂ¢Ã…Â¡Ã‚ ÃƒÂ¯Ã‚Â¸Ã‚  WARNING: Expected {expected_transactions} transactions (ST segments) but processed {self.stats['claims_processed']} claims")
        
        if self.stats['warnings']:
            print(f"\nFirst 5 Warnings:")
            for warning in self.stats['warnings'][:5]:
                print(f"  - {warning}")
        
        if self.stats['errors']:
            print(f"\nFirst 5 Errors:")
            for error in self.stats['errors'][:5]:
                print(f"  - {error}")
    
    def validate_completeness(self):
        """Validate data completeness and integrity"""
        validation_results = {
            'critical_issues': [],
            'warnings': [],
            'data_quality': {}
        }
        
        # Check for critical missing data
        claims_without_patient_control = sum(1 for claim in self.claims if not claim.get('patient_control_number'))
        claims_without_charge_amount = sum(1 for claim in self.claims if not claim.get('charge_amount'))
        claims_without_billing_provider = sum(1 for claim in self.claims if not claim.get('billing_provider_last_name_or_org_name'))
        
        if claims_without_patient_control > 0:
            validation_results['critical_issues'].append(f"{claims_without_patient_control} claims missing patient control numbers")
        
        if claims_without_charge_amount > 0:
            validation_results['critical_issues'].append(f"{claims_without_charge_amount} claims missing charge amounts")
            
        if claims_without_billing_provider > 0:
            validation_results['critical_issues'].append(f"{claims_without_billing_provider} claims missing billing provider")
        
        # Data quality checks
        validation_results['data_quality'] = {
            'claims_with_service_lines': sum(1 for claim in self.claims if claim.get('line_control_number')),
            'claims_with_diagnosis_codes': sum(1 for claim in self.claims if claim.get('principal_diag_code')),
            'claims_with_payer_info': sum(1 for claim in self.claims if claim.get('subscriber_payer_name')),
            'claims_with_patient_info': sum(1 for claim in self.claims if claim.get('patient_last_name'))
        }
        
        return validation_results
    
    def write_csv(self):
        """Write the parsed claims to CSV"""
        # Define all field names in snake_case order
        fieldnames = [
    'id',
    'transaction_type',
    'file_name',
    'interchange_control_number',
    'interchange_date',
    'interchange_time',
    'interchange_sender_id',
    'interchange_receiver_id',
    'functional_group_control_number',
    'functional_group_sender_id',
    'functional_group_receiver_id',
    'functional_group_date',
    'functional_group_time',
    'functional_group_transaction_count',
    'functional_group_trailer_control_number',
    'interchange_functional_group_count',
    'interchange_trailer_control_number',
    'transaction_control_number',
    'transaction_set_purpose_code',
    'originator_application_transaction_id',
    'transaction_creation_date_time',
    'claim_or_encounter_identifier_type',
    'patient_control_number',
    'charge_amount',
    'facility_code',
    'frequency_type_code',
    'assignment_participation_code',
    'assignment_certification_indicator',
    'release_of_information_code',
    'delay_reason_code',
    'benefits_assignment_certification_indicator',
    'patient_signature_source_code',
    'provider_agreement_code',
    'provider_acceptance_assignment_code',
    'insured_signature_source_code',
    'provider_signature_source_code',
    'receiver_name',
    'receiver_first_name',
    'receiver_middle_name',
    'receiver_identification_type',
    'receiver_identifier',
    'submitter_name',
    'submitter_first_name',
    'submitter_middle_name',
    'submitter_identification_type',
    'submitter_identifier',
    'billing_provider_identification_type',
    'billing_provider_identifier',
    'billing_provider_tax_id',
    'billing_provider_last_name_or_org_name',
    'billing_provider_first_name',
    'billing_provider_middle_name',
    'billing_provider_address_line',
    'billing_provider_address_line2',
    'billing_provider_address_city',
    'billing_provider_address_state_code',
    'billing_provider_address_zip_code',
    'billing_provider_provider_taxonomy_code',
    'billing_provider_contact1_name',
    'billing_provider_contact1_contact_number1_type',
    'billing_provider_contact1_contact_number1_number',
    'billing_provider_contact1_contact_number2_type',
    'billing_provider_contact1_contact_number2_number',
    'billing_provider_contact2_name',
    'billing_provider_contact2_contact_number1_type',
    'billing_provider_contact2_contact_number1_number',
    'billing_provider_contact2_contact_number2_type',
    'billing_provider_contact2_contact_number2_number',
    'billing_provider_additional_id1_type',
    'billing_provider_additional_id1_identification',
    'billing_provider_additional_id2_type',
    'billing_provider_additional_id2_identification',
    'subscriber_payer_responsibility_sequence',
    'subscriber_relationship_type',
    'subscriber_group_or_policy_number',
    'subscriber_group_name',
    'subscriber_claim_filing_indicator_code',
    'subscriber_identification_type',
    'subscriber_identifier',
    'subscriber_tax_id',
    'subscriber_last_name',
    'subscriber_first_name',
    'subscriber_middle_name',
    'subscriber_birth_date',
    'subscriber_gender',
    'subscriber_address_line',
    'subscriber_address_line2',
    'subscriber_address_city',
    'subscriber_address_state_code',
    'subscriber_address_zip_code',
    'subscriber_death_date',
    'subscriber_weight',
    'subscriber_pregnancy_indicator',
    'subscriber_payer_identification_type',
    'subscriber_payer_identifier',
    'subscriber_payer_tax_id',
    'subscriber_payer_name',
    'subscriber_payer_address_line',
    'subscriber_payer_address_line2',
    'subscriber_payer_address_city',
    'subscriber_payer_address_state_code',
    'subscriber_payer_address_zip_code',
    'subscriber_payer_additional_id1_type',
    'subscriber_payer_additional_id1_identification',
    'subscriber_payer_additional_id2_type',
    'subscriber_payer_additional_id2_identification',
    'patient_relationship_type',
    'patient_last_name',
    'patient_first_name',
    'patient_middle_name',
    'patient_birth_date',
    'patient_gender',
    'patient_address_line',
    'patient_address_line2',
    'patient_address_city',
    'patient_address_state_code',
    'patient_address_zip_code',
    'patient_death_date',
    'patient_weight',
    'patient_pregnancy_indicator',
    'statement_date_from',
    'statement_date_to',
    'discharge_time',
    'admission_date_and_hour',
    'admission_type_code',
    'admission_source_code',
    'patient_status_code',
    'patient_responsibility_amount',
    'service_authorization_exception_code',
    'referral_number',
    'prior_authorization_number',
    'payer_claim_control_number',
    'subscriber_payer_identification_number',
    'other_subscriber_payer_identification_number',
    'subscriber_supplemental_id',
    'other_subscriber_supplemental_id',
    'clearinghouse_trace_number',
    'repriced_reference_number',
    'adjusted_repriced_reference_number',
    'accident_state',
    'medical_record_number',
    'demonstration_project_identifier',
    'estimated_amount_due',
    'onset_of_current_symptoms_date',
    'initial_treatment_date',
    'latest_visit_consultation_date',
    'acute_manifestation_date',
    'accident_date',
    'last_menstrual_period_date',
    'claim_adjustment1_group',
    'claim_adjustment1_reason_code',
    'claim_adjustment1_amount',
    'claim_adjustment1_quantity',
    'claim_adjustment2_group',
    'claim_adjustment2_reason_code',
    'claim_adjustment2_amount',
    'claim_adjustment2_quantity',
    'claim_adjustment3_group',
    'claim_adjustment3_reason_code',
    'claim_adjustment3_amount',
    'claim_adjustment3_quantity',
    'note',
    'billing_note',
    'treatment_code1',
    'treatment_code2',
    'treatment_code3',
    'principal_diag_code',
    'other_diag1_code',
    'other_diag1_present_on_admission_indicator',
    'other_diag2_code',
    'other_diag2_present_on_admission_indicator',
    'other_diag3_code',
    'other_diag3_present_on_admission_indicator',
    'other_diag4_code',
    'other_diag4_present_on_admission_indicator',
    'other_diag5_code',
    'other_diag5_present_on_admission_indicator',
    'other_diag6_code',
    'other_diag6_present_on_admission_indicator',
    'other_diag7_code',
    'other_diag7_present_on_admission_indicator',
    'other_diag8_code',
    'other_diag8_present_on_admission_indicator',
    'other_diag9_code',
    'other_diag9_present_on_admission_indicator',
    'other_diag10_code',
    'other_diag10_present_on_admission_indicator',
    'other_diag11_code',
    'other_diag11_present_on_admission_indicator',
    'other_diag12_code',
    'other_diag12_present_on_admission_indicator',
    'other_diag13_code',
    'other_diag13_present_on_admission_indicator',
    'other_diag14_code',
    'other_diag14_present_on_admission_indicator',
    'other_diag15_code',
    'other_diag15_present_on_admission_indicator',
    'other_diag16_code',
    'other_diag16_present_on_admission_indicator',
    'other_diag17_code',
    'other_diag17_present_on_admission_indicator',
    'other_diag18_code',
    'other_diag18_present_on_admission_indicator',
    'other_diag19_code',
    'other_diag19_present_on_admission_indicator',
    'other_diag20_code',
    'other_diag20_present_on_admission_indicator',
    'other_diag21_code',
    'other_diag21_present_on_admission_indicator',
    'other_diag22_code',
    'other_diag22_present_on_admission_indicator',
    'other_diag23_code',
    'other_diag23_present_on_admission_indicator',
    'other_diag24_code',
    'other_diag24_present_on_admission_indicator',
    'other_diag25_code',
    'other_diag25_present_on_admission_indicator',
    'admitting_diag_code',
    'reason_for_visit_diag1_code',
    'reason_for_visit_diag2_code',
    'reason_for_visit_diag3_code',
    'external_cause_of_injury_diag1_code',
    'external_cause_of_injury_diag2_code',
    'external_cause_of_injury_diag3_code',
    'drg_code',
    'principal_procedure_code',
    'principal_procedure_occurrence_date',
    'other_procedure1_code',
    'other_procedure1_occurrence_date',
    'other_procedure2_code',
    'other_procedure2_occurrence_date',
    'other_procedure3_code',
    'other_procedure3_occurrence_date',
    'other_procedure4_code',
    'other_procedure4_occurrence_date',
    'other_procedure5_code',
    'other_procedure5_occurrence_date',
    'other_procedure6_code',
    'other_procedure6_occurrence_date',
    'occurrence1_code',
    'occurrence1_occurrence_date',
    'occurrence2_code',
    'occurrence2_occurrence_date',
    'occurrence3_code',
    'occurrence3_occurrence_date',
    'occurrence4_code',
    'occurrence4_occurrence_date',
    'occurrence5_code',
    'occurrence5_occurrence_date',
    'occurrence6_code',
    'occurrence6_occurrence_date',
    'occurrence_span1_code',
    'occurrence_span1_occurrence_date',
    'occurrence_span1_occurrence_end_date',
    'occurrence_span2_code',
    'occurrence_span2_occurrence_date',
    'occurrence_span2_occurrence_end_date',
    'occurrence_span3_code',
    'occurrence_span3_occurrence_date',
    'occurrence_span3_occurrence_end_date',
    'occurrence_span4_code',
    'occurrence_span4_occurrence_date',
    'occurrence_span4_occurrence_end_date',
    'occurrence_span5_code',
    'occurrence_span5_occurrence_date',
    'occurrence_span5_occurrence_end_date',
    'occurrence_span6_code',
    'occurrence_span6_occurrence_date',
    'occurrence_span6_occurrence_end_date',
    'condition1_code',
    'condition2_code',
    'condition3_code',
    'condition4_code',
    'condition5_code',
    'condition6_code',
    'value_info1_code',
    'value_info1_amount',
    'value_info2_code',
    'value_info2_amount',
    'value_info3_code',
    'value_info3_amount',
    'value_info4_code',
    'value_info4_amount',
    'value_info5_code',
    'value_info5_amount',
    'value_info6_code',
    'value_info6_amount',
    'attachment1_report_type_code',
    'attachment1_report_transmission_code',
    'attachment1_control_number',
    'attachment2_report_type_code',
    'attachment2_report_transmission_code',
    'attachment2_control_number',
    'attachment3_report_type_code',
    'attachment3_report_transmission_code',
    'attachment3_control_number',
    'attending_provider_identifier',
    'attending_provider_last_name_or_org_name',
    'attending_provider_first_name',
    'attending_provider_middle_name',
    'attending_provider_provider_taxonomy_code',
    'attending_provider_additional_id1_type',
    'attending_provider_additional_id1_identification',
    'attending_provider_additional_id2_type',
    'attending_provider_additional_id2_identification',
    'operating_physician_identifier',
    'operating_physician_last_name_or_org_name',
    'operating_physician_first_name',
    'operating_physician_middle_name',
    'operating_physician_additional_id1_type',
    'operating_physician_additional_id1_identification',
    'operating_physician_additional_id2_type',
    'operating_physician_additional_id2_identification',
    'other_operating_physician_identifier',
    'other_operating_physician_last_name_or_org_name',
    'other_operating_physician_first_name',
    'other_operating_physician_middle_name',
    'other_operating_physician_additional_id1_type',
    'other_operating_physician_additional_id1_identification',
    'other_operating_physician_additional_id2_type',
    'other_operating_physician_additional_id2_identification',
    'referring_provider_identifier',
    'referring_provider_last_name_or_org_name',
    'referring_provider_first_name',
    'referring_provider_middle_name',
    'referring_provider_additional_id1_type',
    'referring_provider_additional_id1_identification',
    'referring_provider_additional_id2_type',
    'referring_provider_additional_id2_identification',
    'rendering_provider_identifier',
    'rendering_provider_last_name_or_org_name',
    'rendering_provider_first_name',
    'rendering_provider_middle_name',
    'rendering_provider_additional_id1_type',
    'rendering_provider_additional_id1_identification',
    'rendering_provider_additional_id2_type',
    'rendering_provider_additional_id2_identification',
    'pay_to_provider_last_name_or_org_name',
    'pay_to_provider_first_name',
    'pay_to_provider_middle_name',
    'pay_to_provider_identification_type',
    'pay_to_provider_identifier',
    'service_facility_identifier',
    'service_facility_name',
    'service_facility_address_line',
    'service_facility_address_line2',
    'service_facility_address_city',
    'service_facility_address_state_code',
    'service_facility_address_zip_code',
    'service_facility_additional_id1_type',
    'service_facility_additional_id1_identification',
    'service_facility_additional_id2_type',
    'service_facility_additional_id2_identification',
    'other_subscriber_payer_responsibility_sequence',
    'other_subscriber_relationship_type',
    'other_subscriber_group_or_policy_number',
    'other_subscriber_group_name',
    'other_subscriber_claim_filing_indicator_code',
    'other_subscriber_identification_type',
    'other_subscriber_identifier',
    'other_subscriber_tax_id',
    'other_subscriber_last_name',
    'other_subscriber_first_name',
    'other_subscriber_middle_name',
    'other_subscriber_address_line',
    'other_subscriber_address_line2',
    'other_subscriber_address_city',
    'other_subscriber_address_state_code',
    'other_subscriber_address_zip_code',
    'other_subscriber_adjustment1_group',
    'other_subscriber_adjustment1_reason_code',
    'other_subscriber_adjustment1_amount',
    'other_subscriber_adjustment1_quantity',
    'other_subscriber_adjustment2_group',
    'other_subscriber_adjustment2_reason_code',
    'other_subscriber_adjustment2_amount',
    'other_subscriber_adjustment2_quantity',
    'other_subscriber_adjustment3_group',
    'other_subscriber_adjustment3_reason_code',
    'other_subscriber_adjustment3_amount',
    'other_subscriber_adjustment3_quantity',
    'other_subscriber_payer_paid_amount',
    'other_subscriber_non_covered_amount',
    'other_subscriber_remaining_patient_liability_amount',
    'other_subscriber_payer_claim_control_number',
    'other_subscriber_payer_identification_type',
    'other_subscriber_payer_identifier',
    'other_subscriber_payer_tax_id',
    'other_subscriber_payer_name',
    'other_subscriber_payer_address_line',
    'other_subscriber_payer_address_line2',
    'other_subscriber_payer_address_city',
    'other_subscriber_payer_address_state_code',
    'other_subscriber_payer_address_zip_code',
    'other_subscriber_payer_additional_id1_type',
    'other_subscriber_payer_additional_id1_identification',
    'other_subscriber_payer_additional_id2_type',
    'other_subscriber_payer_additional_id2_identification',
    'line_control_number',
    'line_revenue_code_code',
    'line_procedure_code',
    'line_procedure_desc_from_claim',
    'line_procedure_modifier1_code',
    'line_procedure_modifier2_code',
    'line_procedure_modifier3_code',
    'line_procedure_modifier4_code',
    'line_charge_amount',
    'line_unit_type',
    'line_unit_count',
    'line_non_covered_amount',
    'line_service_date_from',
    'line_service_date_to',
    'line_date_last_seen',
    'line_estimated_amount_due',
    'line_repriced_reference_number',
    'line_adjusted_repriced_reference_number',
    'line_service_tax_amount',
    'line_facility_tax_amount',
    'line_third_party_note',
    'line_adjustment1_group',
    'line_adjustment1_reason_code',
    'line_adjustment1_amount',
    'line_adjustment1_quantity',
    'line_adjustment2_group',
    'line_adjustment2_reason_code',
    'line_adjustment2_amount',
    'line_adjustment2_quantity',
    'line_adjustment3_group',
    'line_adjustment3_reason_code',
    'line_adjustment3_amount',
    'line_adjustment3_quantity',
    'line_drug_code',
    'line_drug_quantity',
    'line_drug_unit_type',
    'line_prescription_number',
    'line_payer_identifier',
    'line_paid_amount',
    'line_adjudicated_procedure_code',
    'line_adjudicated_modifier1',
    'line_adjudicated_modifier2',
    'line_adjudicated_modifier3',
    'line_adjudicated_modifier4',
    'line_units_paid',
    'line_adjudicated_revenue_code',
    'line_attachment1_report_type_code',
    'line_attachment1_report_transmission_code',
    'line_attachment1_control_number',
    'line_attachment2_report_type_code',
    'patient_identification_type',
    'patient_identifier',
    'line_attachment2_control_number',
    'line_attachment2_report_transmission_code',
    'line_attachment3_control_number',
    'line_attachment3_report_transmission_code',
    'line_attachment3_report_type_code',
    'line_operating_physician_additional_id1_identification',
    'line_operating_physician_additional_id1_type',
    'line_operating_physician_additional_id2_identification',
    'line_operating_physician_additional_id2_type',
    'line_operating_physician_first_name',
    'line_operating_physician_identifier',
    'line_operating_physician_last_name_or_org_name',
    'line_operating_physician_middle_name',
    'line_other_operating_physician_additional_id1_identification',
    'line_other_operating_physician_additional_id1_type',
    'line_other_operating_physician_additional_id2_identification',
    'line_other_operating_physician_additional_id2_type',
    'line_other_operating_physician_first_name',
    'line_other_operating_physician_identifier',
    'line_other_operating_physician_last_name_or_org_name',
    'line_other_operating_physician_middle_name',
    'line_referring_provider_additional_id1_identification',
    'line_referring_provider_additional_id1_type',
    'line_referring_provider_additional_id2_identification',
    'line_referring_provider_additional_id2_type',
    'line_referring_provider_first_name',
    'line_referring_provider_identifier',
    'line_referring_provider_last_name_or_org_name',
    'line_referring_provider_middle_name',
    'line_rendering_provider_additional_id1_identification',
    'line_rendering_provider_additional_id1_type',
    'line_rendering_provider_additional_id2_identification',
    'line_rendering_provider_additional_id2_type',
    'line_rendering_provider_first_name',
    'line_rendering_provider_identifier',
    'line_rendering_provider_last_name_or_org_name',
    'line_rendering_provider_middle_name'
]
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
        print("Usage: python 837P_parser.py input_file.edi output_file.csv")
        sys.exit(1)
    
    input_file = sys.argv[1]
    output_file = sys.argv[2]
    
    print(f"Processing EDI file: {input_file}")
    
    # Create parser and process the file
    parser = EDI837Parser(input_file, output_file)
    
    try:
        parser.process_file()
        
        # Validate completeness before writing
        validation = parser.validate_completeness()
        parser.write_csv()
        print(f"\nSuccessfully converted {len(parser.claims)} claims to CSV: {output_file}")
        
        # Final validation summary
        print(f"\nFINAL SUMMARY:")
        print(f"  - Input file: {input_file}")
        print(f"  - Output file: {output_file}")
        print(f"  - Total segments: {parser.stats['total_segments']}")
        print(f"  - Claims generated: {len(parser.claims)}")
        print(f"  - Warnings: {len(parser.stats['warnings'])}")
        print(f"  - Errors: {len(parser.stats['errors'])}")
        
    except Exception as e:
        print(f"Error processing file: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    main()