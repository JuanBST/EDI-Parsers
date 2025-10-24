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
def parse_837i_file(input_file, output_file):
    """Parse an 837I EDI file and convert it to CSV. Returns True if successful."""
    try:
        parser = EDI837Parser(input_file, output_file)
        parser.process_file()
        parser.write_csv()
        return True
    except Exception as e:
        print(f"Error parsing 837I file: {e}")
        return False

class EDI837Parser:
    def __init__(self, input_file, output_file):
        self.input_file = input_file
        self.output_file = output_file
        self.current_claim = {}
        self.service_lines = []
        self.claims = []
        self.last_nm1_entity = None
        self.hl_stack = []  # To track HL segments and their levels
        self.last_segment = ''
        

    def parse_segment(self, segment):
        """Parse a segment into its elements"""
        elements = segment.strip().split('*')
        return elements
    
    def reset_claim(self):
        """Reset current claim data"""
        self.current_claim = defaultdict(str)
        self.service_lines = []
        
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
        except:
            pass
        
        return date_str
    
    def process_file(self):
        """Main processing function"""
        with open(self.input_file, 'r') as f:
            content = f.read()
        
        # Split into segments (handle both ~ and ~\n as delimiters)
        segments = content.replace('~\n', '~').split('~')
        
        current_hl_level = ''
        current_subscriber_level = ''
        diagnosis_counter = 1
        procedure_counter = 1
        line_counter = 0
        
        for segment in segments:
            if not segment.strip():
                continue
                
            elements = self.parse_segment(segment)
            segment_id = elements[0]
            
            # Transaction header info
            # if segment_id == 'ST':
            #     self.reset_claim()
            #     self.current_claim['transaction_type'] = '837I'  # Institutional
            #     if len(elements) > 2:
            #         self.current_claim['transaction_control_number'] = elements[2]
            
            if segment_id == 'ST':
                self.reset_claim()
                self.current_claim['transaction_type'] = '837I'  # Institutional

                # ST01 - Transaction Set Identifier Code
                self.current_claim['transaction_identifier_code'] = elements[1] if len(elements) > 1 else ''
                
                # ST02 - Transaction Set Control Number
                self.current_claim['transaction_control_number'] = elements[2] if len(elements) > 2 else ''
                
                # ST03 - Implementation Convention Reference
                self.current_claim['implementation_convention_reference'] = elements[3] if len(elements) > 3 else ''


            elif segment_id == 'BHT':
                # BHT01 - Hierarchical Structure Code
                self.current_claim['hierarchical_structure_code'] = elements[1] if len(elements) > 1 else ''
                
                # BHT02 - Transaction Set Purpose Code
                self.current_claim['transaction_set_purpose_code'] = elements[2] if len(elements) > 2 else ''
                
                # BHT03 - Originator Application Transaction Identifier
                self.current_claim['originator_application_transaction_id'] = elements[3] if len(elements) > 3 else ''
                
                # BHT04 - Transaction Set Creation Date
                self.current_claim['transaction_set_creation_date'] = self.parse_date(elements[4], 'D8') if len(elements) > 4 else ''
                
                # BHT05 - Transaction Set Creation Time
                self.current_claim['transaction_set_creation_time'] = elements[5] if len(elements) > 5 else ''
                
                # BHT06 - Claim or Encounter Identifier
                self.current_claim['claim_or_encounter_identifier'] = elements[6] if len(elements) > 6 else ''


            # Hierarchical Level
            # elif segment_id == 'HL':
            #     if len(elements) > 3:
            #         current_hl_level = elements[3]
            #         if current_hl_level == '20':  # Billing Provider
            #             current_subscriber_level = 'billing'
            #         elif current_hl_level == '22':  # Subscriber
            #             current_subscriber_level = 'subscriber'
            #         elif current_hl_level == '23':  # Dependent
            #             current_subscriber_level = 'patient'

            elif segment_id == 'HL':
                # HL01 - Hierarchical ID Number
                hl_id = elements[1] if len(elements) > 1 else ''
                
                # HL02 - Hierarchical Parent ID Number
                hl_parent_id = elements[2] if len(elements) > 2 else ''
                
                # HL03 - Hierarchical Level Code
                hl_level_code = elements[3] if len(elements) > 3 else ''
                
                # HL04 - Hierarchical Child Code
                hl_child_code = elements[4] if len(elements) > 4 else ''
                
                # Store in claim
                if hl_level_code == '20':  # Billing Provider Level
                    self.current_claim['billing_hl_id'] = hl_id
                    self.current_claim['billing_hl_parent_id'] = hl_parent_id
                    self.current_claim['billing_hl_level_code'] = hl_level_code
                    self.current_claim['billing_hl_child_code'] = hl_child_code
                    current_subscriber_level = 'billing'
                    
                elif hl_level_code == '22':  # Subscriber Level
                    self.current_claim['subscriber_hl_id'] = hl_id
                    self.current_claim['subscriber_hl_parent_id'] = hl_parent_id
                    self.current_claim['subscriber_hl_level_code'] = hl_level_code
                    self.current_claim['subscriber_hl_child_code'] = hl_child_code
                    current_subscriber_level = 'subscriber'
                    
                elif hl_level_code == '23':  # Patient/Dependent Level
                    self.current_claim['patient_hl_id'] = hl_id
                    self.current_claim['patient_hl_parent_id'] = hl_parent_id
                    self.current_claim['patient_hl_level_code'] = hl_level_code
                    self.current_claim['patient_hl_child_code'] = hl_child_code
                    current_subscriber_level = 'patient'
                
                # Update the HL stack for tracking
                self.hl_stack.append({
                    'hl_id': hl_id,
                    'parent_id': hl_parent_id,
                    'level_code': hl_level_code,
                    'child_code': hl_child_code,
                    'subscriber_level': current_subscriber_level
                })
                
                # Store current level for other segments to reference
                current_hl_level = hl_level_code



            # Name segments
            elif segment_id == 'NM1':
                entity_code = elements[1] if len(elements) > 1 else ''
                self.last_nm1_entity = entity_code  # Track what we just saw
                
                # Billing Provider (85)
                if entity_code == '85':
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

################################################################################################################################################################

                # Submitter (41)  
                elif entity_code == '41':  
                    self.current_claim['submitter_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''  
                    self.current_claim['submitter_first_name'] = elements[4] if len(elements) > 4 else ''  
                    self.current_claim['submitter_middle_name'] = elements[5] if len(elements) > 5 else ''  
                    if len(elements) > 9:  
                        self.current_claim['submitter_identification_type'] = elements[8]  
                        self.current_claim['submitter_identifier'] = elements[9]  
                
                # Receiver (40)  
                elif entity_code == '40':  
                    self.current_claim['receiver_last_name_or_org_name'] = elements[3] if len(elements) > 3 else ''  
                    self.current_claim['receiver_first_name'] = elements[4] if len(elements) > 4 else ''  
                    self.current_claim['receiver_middle_name'] = elements[5] if len(elements) > 5 else ''  
                    if len(elements) > 9:  
                        self.current_claim['receiver_identification_type'] = elements[8]  
                        self.current_claim['receiver_identifier'] = elements[9]

################################################################################################################################################################


            # Address Line 1

            elif segment_id == 'N3':  
                # Check if this is a payer address (follows NM1*PR)  
                if self.last_nm1_entity == 'PR':  
                    if current_subscriber_level == 'subscriber':  
                        self.current_claim['subscriber_payer_address_line'] = elements[1] if len(elements) > 1 else ''  
                        self.current_claim['subscriber_payer_address_line2'] = elements[2] if len(elements) > 2 else ''  
                    else:  
                        self.current_claim['other_subscriber_payer_address_line'] = elements[1] if len(elements) > 1 else ''  
                        self.current_claim['other_subscriber_payer_address_line2'] = elements[2] if len(elements) > 2 else ''  
                elif current_hl_level == '20':  # Billing Provider  
                    self.current_claim['billing_provider_address_line'] = elements[1] if len(elements) > 1 else ''  
                    self.current_claim['billing_provider_address_line2'] = elements[2] if len(elements) > 2 else ''
###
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
###

            # City, State, Zip
###
            elif segment_id == 'N4':  
                # Check if this is a payer address (follows NM1*PR)  
                if self.last_nm1_entity == 'PR':  
                    if current_subscriber_level == 'subscriber':  
                        self.current_claim['subscriber_payer_address_city'] = elements[1] if len(elements) > 1 else ''  
                        self.current_claim['subscriber_payer_address_state_code'] = elements[2] if len(elements) > 2 else ''  
                        self.current_claim['subscriber_payer_address_zip_code'] = elements[3] if len(elements) > 3 else ''  
                    else:  
                        self.current_claim['other_subscriber_payer_address_city'] = elements[1] if len(elements) > 1 else ''  
                        self.current_claim['other_subscriber_payer_address_state_code'] = elements[2] if len(elements) > 2 else ''  
                        self.current_claim['other_subscriber_payer_address_zip_code'] = elements[3] if len(elements) > 3 else ''  
                elif current_hl_level == '20':  # Billing Provider  
                    self.current_claim['billing_provider_address_city'] = elements[1] if len(elements) > 1 else ''  
                    self.current_claim['billing_provider_address_state_code'] = elements[2] if len(elements) > 2 else ''  
                    self.current_claim['billing_provider_address_zip_code'] = elements[3] if len(elements) > 3 else ''
###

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
            
            # Reference Numbers
            # elif segment_id == 'REF':
            #     ref_type = elements[1] if len(elements) > 1 else ''
            #     ref_value = elements[2] if len(elements) > 2 else ''
                
                # if ref_type == 'EI':  # Employer ID (Tax ID)
                #     if current_hl_level == '20':
                #         self.current_claim['billing_provider_tax_id'] = ref_value
                #     elif current_hl_level == '22':
                #         self.current_claim['subscriber_tax_id'] = ref_value
                # elif ref_type == 'EA':  # Medical Record Number
                #     self.current_claim['medical_record_number'] = ref_value
                # elif ref_type == '9F':  # Referral Number
                #     self.current_claim['referral_number'] = ref_value
                # elif ref_type == 'G1':  # Prior Authorization
                #     self.current_claim['prior_authorization_number'] = ref_value
                # elif ref_type == 'F8':  # Payer Claim Control Number
                #     self.current_claim['payer_claim_control_number'] = ref_value
                # elif ref_type == 'D9':  # Clearinghouse Trace Number
                #     self.current_claim['clearinghouse_trace_number'] = ref_value
                # elif ref_type == '9A':  # Repriced Reference Number
                #     self.current_claim['repriced_reference_number'] = ref_value
                # elif ref_type == '9C':  # Adjusted Repriced Reference Number
                #     self.current_claim['adjusted_repriced_reference_number'] = ref_value
                # elif ref_type == 'P4':  # Demonstration Project ID
                #     self.current_claim['demonstration_project_identifier'] = ref_value
                # elif ref_type == '6R':  # Line Item Control Number
                #     if self.service_lines:
                #         self.service_lines[-1]['line_control_number'] = ref_value
            

            elif segment_id == 'REF':
                ref_qualifier = elements[1] if len(elements) > 1 else ''
                ref_value = elements[2] if len(elements) > 2 else ''
                
                # Determine context based on current position
                current_hl_level = self.hl_stack[-1]['level_code'] if self.hl_stack else None
                current_subscriber_level = self.hl_stack[-1].get('subscriber_level', 'subscriber') if self.hl_stack else 'subscriber'
                
                # Check if we're at service line level (after LX segment)
                at_service_line = len(self.service_lines) > 0
                
                # Line Item Control Number (at service line level)
                if ref_qualifier == '6R' and at_service_line:
                    self.service_lines[-1]['line_item_control_number'] = ref_value
                
                # Medical Record Number (at claim level)
                elif ref_qualifier == 'EA':
                    self.current_claim['patient_control_number'] = ref_value
                
                # Prior Authorization Number (at claim level)
                elif ref_qualifier == 'G1':
                    self.current_claim['prior_authorization_number'] = ref_value
                
                # Payer Claim Control Number (at claim level)
                elif ref_qualifier == '2U':
                    self.current_claim['payer_claim_control_number'] = ref_value
                
                # Billing Type (at claim level)
                elif ref_qualifier == 'BLT':
                    self.current_claim['billing_type'] = ref_value
                
                # Patient Account Number (at claim level)
                elif ref_qualifier == 'EJ':
                    self.current_claim['patient_account_number'] = ref_value
                
                # Original Reference Number (at claim level)
                elif ref_qualifier == 'F8':
                    self.current_claim['original_reference_number'] = ref_value
                
                # Social Security Number (at subscriber/patient level)
                elif ref_qualifier == 'SY':
                    if current_hl_level == '22':  # Subscriber level
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_ssn'] = ref_value
                        else:
                            self.current_claim['other_subscriber_ssn'] = ref_value
                    elif current_hl_level == '23':  # Patient level
                        self.current_claim['patient_ssn'] = ref_value
                
                # Property and Casualty Claim Number (at claim level)
                elif ref_qualifier == 'Y4':
                    self.current_claim['property_casualty_claim_number'] = ref_value
                
                # Employer/Tax ID (at provider level - HL 20)
                elif ref_qualifier == 'EI':
                    if current_hl_level == '20':
                        self.current_claim['billing_provider_tax_id'] = ref_value
                    else:
                        # Could also be at claim level for other purposes
                        self.current_claim['employer_id'] = ref_value
                
                # Repriced Claim Number
                elif ref_qualifier == '9A':
                    self.current_claim['repriced_claim_number'] = ref_value
                
                # Adjusted Repriced Claim Number
                elif ref_qualifier == '9C':
                    self.current_claim['adjusted_repriced_claim_number'] = ref_value
                
                # Investigational Device Exemption Number
                elif ref_qualifier == 'LX':
                    self.current_claim['investigational_device_exemption_number'] = ref_value
                
                # Claim Identifier for Transmission Intermediaries
                elif ref_qualifier == 'D9':
                    self.current_claim['claim_identifier_transmission_intermediary'] = ref_value
                
                # Medical Record Identification Number
                elif ref_qualifier == 'X4':
                    self.current_claim['medical_record_identification_number'] = ref_value
                
                # Demonstration Project Identifier
                elif ref_qualifier == 'P4':
                    self.current_claim['demonstration_project_identifier'] = ref_value
                
                # Care Plan Oversight
                elif ref_qualifier == '1J':
                    self.current_claim['care_plan_oversight_number'] = ref_value
                
                # Referral Number
                elif ref_qualifier == '9F':
                    self.current_claim['referral_number'] = ref_value
                
                # Service Authorization Exception Code
                elif ref_qualifier == '4N':
                    self.current_claim['service_authorization_exception_code'] = ref_value
                
                # Mammography Certification Number
                elif ref_qualifier == 'EW':
                    self.current_claim['mammography_certification_number'] = ref_value
                
                # Clinical Laboratory Improvement Amendment (CLIA) Number
                elif ref_qualifier == 'X4':
                    if current_hl_level == '20':
                        self.current_claim['clia_number'] = ref_value
                
                # Peer Review Organization (PRO) Approval Number
                elif ref_qualifier == 'G4':
                    self.current_claim['pro_approval_number'] = ref_value
                    # elif ref_qualifier == '9F':

######


            # Subscriber Information
            elif segment_id == 'SBR':
                self.current_claim['subscriber_payer_responsibility_sequence'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['subscriber_relationship_type'] = elements[2] if len(elements) > 2 else ''
                self.current_claim['subscriber_group_or_policy_number'] = elements[3] if len(elements) > 3 else ''
                self.current_claim['subscriber_group_name'] = elements[4] if len(elements) > 4 else ''
                self.current_claim['subscriber_claim_filing_indicator_code'] = elements[9] if len(elements) > 9 else ''

###############################################

            # Other Insurance Information
            elif segment_id == 'OI':
                if current_subscriber_level == 'subscriber':
                    self.current_claim['subscriber_claim_filing_indicator_code_oi'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['subscriber_claim_submission_reason_code'] = elements[2] if len(elements) > 2 else ''
                    self.current_claim['subscriber_benefits_assignment_certification_indicator'] = elements[3] if len(elements) > 3 else ''
                    self.current_claim['subscriber_patient_signature_source_code'] = elements[4] if len(elements) > 4 else ''
                    self.current_claim['subscriber_provider_agreement_code'] = elements[5] if len(elements) > 5 else ''
                    self.current_claim['subscriber_release_of_information_code'] = elements[6] if len(elements) > 6 else ''
                else:  # Other subscriber
                    self.current_claim['other_subscriber_claim_filing_indicator_code_oi'] = elements[1] if len(elements) > 1 else ''
                    self.current_claim['other_subscriber_claim_submission_reason_code'] = elements[2] if len(elements) > 2 else ''
                    self.current_claim['other_subscriber_benefits_assignment_certification_indicator'] = elements[3] if len(elements) > 3 else ''
                    self.current_claim['other_subscriber_patient_signature_source_code'] = elements[4] if len(elements) > 4 else ''
                    self.current_claim['other_subscriber_provider_agreement_code'] = elements[5] if len(elements) > 5 else ''
                    self.current_claim['other_subscriber_release_of_information_code'] = elements[6] if len(elements) > 6 else ''

#################################################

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
            # elif segment_id == 'CLM':
            #     self.current_claim['patient_control_number'] = elements[1] if len(elements) > 1 else ''
            #     self.current_claim['charge_amount'] = elements[2] if len(elements) > 2 else ''
                
            #     # Parse Place of Service and Frequency codes from element 5
            #     if len(elements) > 5:
            #         facility_info = elements[5].split('>')
            #         if len(facility_info) > 0:
            #             self.current_claim['facility_code'] = facility_info[0]
            #         if len(facility_info) > 2:
            #             self.current_claim['frequency_type_code'] = facility_info[2]
                
            #     self.current_claim['assignment_participation_code'] = elements[7] if len(elements) > 7 else ''
            #     self.current_claim['assignment_certification_indicator'] = elements[8] if len(elements) > 8 else ''
            #     self.current_claim['release_of_information_code'] = elements[9] if len(elements) > 9 else ''
            #     self.current_claim['delay_reason_code'] = elements[11] if len(elements) > 11 else ''

            elif segment_id == 'CLM':
                # CLM01 - Claim Identifier
                self.current_claim['claim_identifier'] = elements[1] if len(elements) > 1 else ''
                
                # CLM02 - Total Claim Charge Amount
                self.current_claim['claim_charge_amount'] = elements[2] if len(elements) > 2 else ''
                
                # CLM03 - Claim Filing Indicator Code
                self.current_claim['claim_filing_indicator_code'] = elements[3] if len(elements) > 3 else ''
                
                # CLM04 - Non-Institutional Claim Type Code
                self.current_claim['non_institutional_claim_type_code'] = elements[4] if len(elements) > 4 else ''
                
                # CLM05 - Facility Code Information (composite)
                if len(elements) > 5 and elements[5]:
                    facility_info = elements[5].split('>')
                    self.current_claim['facility_type_code'] = facility_info[0] if len(facility_info) > 0 else ''
                    self.current_claim['claim_frequency_code'] = facility_info[1] if len(facility_info) > 1 else ''
                    self.current_claim['bill_type_code'] = facility_info[2] if len(facility_info) > 2 else ''
                
                # CLM06 - Provider or Supplier Signature Indicator
                self.current_claim['provider_signature_indicator'] = elements[6] if len(elements) > 6 else ''
                
                # CLM07 - Medicare Assignment Code
                self.current_claim['medicare_assignment_code'] = elements[7] if len(elements) > 7 else ''
                
                # CLM08 - Benefits Assignment Certification Indicator
                self.current_claim['benefits_assignment_certification'] = elements[8] if len(elements) > 8 else ''
                
                # CLM09 - Release of Information Code
                self.current_claim['release_of_information_code'] = elements[9] if len(elements) > 9 else ''
                
                # CLM10 - Patient Signature Source Code
                self.current_claim['patient_signature_source_code'] = elements[10] if len(elements) > 10 else ''
                
                # CLM11 - Related Causes Information (composite)
                if len(elements) > 11 and elements[11]:
                    causes_info = elements[11].split('>')
                    self.current_claim['related_causes_code1'] = causes_info[0] if len(causes_info) > 0 else ''
                    self.current_claim['related_causes_code2'] = causes_info[1] if len(causes_info) > 1 else ''
                    self.current_claim['related_causes_code3'] = causes_info[2] if len(causes_info) > 2 else ''
                    self.current_claim['auto_accident_state_code'] = causes_info[3] if len(causes_info) > 3 else ''
                    self.current_claim['country_code'] = causes_info[4] if len(causes_info) > 4 else ''
                
                # CLM12 - Special Program Code
                self.current_claim['special_program_code'] = elements[12] if len(elements) > 12 else ''
                
                # CLM13 - (Not used in 837I)
                
                # CLM14 - (Not used in 837I)
                
                # CLM15 - (Not used in 837I)
                
                # CLM16 - (Not used in 837I)
                
                # CLM17 - (Not used in 837I)
                
                # CLM18 - (Not used in 837I)
                
                # CLM19 - Claim Frequency Type Code
                self.current_claim['claim_frequency_type_code'] = elements[19] if len(elements) > 19 else ''
                
                # CLM20 - Delay Reason Code
                self.current_claim['delay_reason_code'] = elements[20] if len(elements) > 20 else ''




            # Date/Time Period
            # elif segment_id == 'DTP':
            #     date_type = elements[1] if len(elements) > 1 else ''
            #     date_format = elements[2] if len(elements) > 2 else ''
            #     date_value = elements[3] if len(elements) > 3 else ''
                
            #     if date_type == '096':  # Discharge Hour
            #         self.current_claim['discharge_time'] = self.parse_date(date_value, date_format)
            #     elif date_type == '434':  # Statement Dates
            #         dates = self.parse_date(date_value, date_format)
            #         if ' to ' in dates:
            #             date_parts = dates.split(' to ')
            #             self.current_claim['statement_date_from'] = date_parts[0]
            #             self.current_claim['statement_date_to'] = date_parts[1]
            #         else:
            #             self.current_claim['statement_date_from'] = dates
            #             self.current_claim['statement_date_to'] = dates
            #     elif date_type == '435':  # Admission Date and Hour
            #         self.current_claim['admission_date_and_hour'] = self.parse_date(date_value, date_format)
            #     elif date_type == '472':  # Service Date
            #         if self.service_lines:
            #             service_date = self.parse_date(date_value, date_format)
            #             self.service_lines[-1]['line_service_date_from'] = service_date
            #             self.service_lines[-1]['line_service_date_to'] = service_date

            elif segment_id == 'DTP':
                date_type = elements[1] if len(elements) > 1 else ''
                date_format = elements[2] if len(elements) > 2 else ''
                date_value = elements[3] if len(elements) > 3 else ''
                
                # Determine current context
                current_hl_level = self.hl_stack[-1]['level_code'] if self.hl_stack else None
                current_subscriber_level = self.hl_stack[-1].get('subscriber_level', 'subscriber') if self.hl_stack else 'subscriber'
                
                # Service Line Level Dates
                if date_type == '472':  # Service Date
                    if self.service_lines:
                        service_date = self.parse_date(date_value, date_format)
                        if ' to ' in service_date:
                            date_parts = service_date.split(' to ')
                            self.service_lines[-1]['line_service_date_from'] = date_parts[0]
                            self.service_lines[-1]['line_service_date_to'] = date_parts[1]
                        else:
                            self.service_lines[-1]['line_service_date_from'] = service_date
                            self.service_lines[-1]['line_service_date_to'] = service_date
                
                elif date_type == '471':  # Prescription Date
                    if self.service_lines:
                        self.service_lines[-1]['prescription_date'] = self.parse_date(date_value, date_format)
                
                # Subscriber/Patient Level Dates
                elif date_type == '368':  # Date of Birth
                    dob = self.parse_date(date_value, date_format)
                    if current_hl_level == '22':  # Subscriber
                        if current_subscriber_level == 'subscriber':
                            self.current_claim['subscriber_date_of_birth'] = dob
                        else:
                            self.current_claim['other_subscriber_date_of_birth'] = dob
                    elif current_hl_level == '23':  # Patient/Dependent
                        self.current_claim['patient_date_of_birth'] = dob
                
                elif date_type == '573':  # Date of Death
                    dod = self.parse_date(date_value, date_format)
                    if current_hl_level == '23':  # Patient
                        self.current_claim['patient_date_of_death'] = dod
                    else:
                        self.current_claim['subscriber_date_of_death'] = dod
                
                # Claim Level Dates
                elif date_type == '096':  # Discharge Hour
                    self.current_claim['discharge_hour'] = self.parse_date(date_value, date_format)
                
                elif date_type == '434':  # Statement Dates (Billing Period)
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
                
                elif date_type == '050':  # Received Date
                    self.current_claim['received_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '431':  # Onset of Current Illness/Symptom
                    self.current_claim['onset_of_current_illness_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '454':  # Initial Treatment Date
                    self.current_claim['initial_treatment_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '304':  # Latest Visit or Consultation
                    self.current_claim['latest_visit_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '453':  # Acute Manifestation
                    self.current_claim['acute_manifestation_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '439':  # Accident Date
                    self.current_claim['accident_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '484':  # Last Menstrual Period
                    self.current_claim['last_menstrual_period_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '455':  # Last X-ray Date
                    self.current_claim['last_xray_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '314':  # Disability Dates
                    dates = self.parse_date(date_value, date_format)
                    if ' to ' in dates:
                        date_parts = dates.split(' to ')
                        self.current_claim['disability_from_date'] = date_parts[0]
                        self.current_claim['disability_to_date'] = date_parts[1]
                    else:
                        self.current_claim['disability_from_date'] = dates
                        self.current_claim['disability_to_date'] = dates
                
                elif date_type == '360':  # Certification Revision Date
                    self.current_claim['certification_revision_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '297':  # Certification Date
                    self.current_claim['certification_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '296':  # Begin Therapy Date
                    self.current_claim['begin_therapy_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '481':  # Estimated Date of Birth
                    self.current_claim['estimated_date_of_birth'] = self.parse_date(date_value, date_format)
                
                elif date_type == '738':  # Most Recent Hemoglobin or Hematocrit
                    self.current_claim['most_recent_hemoglobin_date'] = self.parse_date(date_value, date_format)
                
                elif date_type == '739':  # Most Recent Serum Creatinine
                    self.current_claim['most_recent_serum_creatinine_date'] = self.parse_date(date_value, date_format)


            # Institutional Claim Code
            elif segment_id == 'CL1':
                self.current_claim['admission_type_code'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['admission_source_code'] = elements[2] if len(elements) > 2 else ''
                self.current_claim['patient_status_code'] = elements[3] if len(elements) > 3 else ''
            
            # Patient Amount Paid
            # elif segment_id == 'AMT':
            #     amt_type = elements[1] if len(elements) > 1 else ''
            #     if amt_type == 'F5':  # Patient Responsibility Amount
            #         self.current_claim['patient_responsibility_amount'] = elements[2] if len(elements) > 2 else ''

            elif segment_id == 'AMT':
                amt_qualifier = elements[1] if len(elements) > 1 else ''
                amt_value = elements[2] if len(elements) > 2 else ''
                
                # Determine if we're at service line level
                at_service_line = len(self.service_lines) > 0 and not any(
                    seg in self.last_segment for seg in ['CLM', 'SBR', 'NM1', 'N3', 'N4']
                )
                
                # Service Line Level Amounts
                if at_service_line:
                    if amt_qualifier == 'EAF':  # Estimated Amount Due
                        self.service_lines[-1]['line_estimated_amount_due'] = amt_value
                    elif amt_qualifier == 'D':  # Discount Amount
                        self.service_lines[-1]['line_discount_amount'] = amt_value
                    elif amt_qualifier == 'T':  # Tax Amount
                        self.service_lines[-1]['line_tax_amount'] = amt_value
                    elif amt_qualifier == 'F4':  # Postage Claimed
                        self.service_lines[-1]['line_postage_claimed_amount'] = amt_value
                
                # Claim Level Amounts
                else:
                    if amt_qualifier == 'F5':  # Patient Amount Paid
                        self.current_claim['patient_amount_paid'] = amt_value
                    
                    elif amt_qualifier == 'EAF':  # Estimated Amount Due
                        self.current_claim['estimated_amount_due'] = amt_value
                    
                    elif amt_qualifier == 'D':  # Discount Amount
                        self.current_claim['discount_amount'] = amt_value
                    
                    elif amt_qualifier == 'A8':  # Covered Actual
                        self.current_claim['covered_actual_amount'] = amt_value
                    
                    elif amt_qualifier == 'NE':  # Non-Covered Estimated
                        self.current_claim['non_covered_estimated_amount'] = amt_value
                    
                    elif amt_qualifier == 'T':  # Tax
                        self.current_claim['tax_amount'] = amt_value
                    
                    elif amt_qualifier == 'T2':  # Total Purchased Service Amount
                        self.current_claim['total_purchased_service_amount'] = amt_value
                    
                    elif amt_qualifier == 'F4':  # Postage Claimed Amount
                        self.current_claim['postage_claimed_amount'] = amt_value
                    
                    elif amt_qualifier == 'MA':  # Medicare Paid Amount (100%)
                        self.current_claim['medicare_paid_amount_100'] = amt_value
                    
                    elif amt_qualifier == 'MB':  # Medicare Paid Amount (80%)
                        self.current_claim['medicare_paid_amount_80'] = amt_value
                    
                    elif amt_qualifier == 'ZK':  # Federal Medicare/Medicaid Payment Mandate - Category 1
                        self.current_claim['federal_medicare_payment_mandate_cat1'] = amt_value
                    
                    elif amt_qualifier == 'ZL':  # Federal Medicare/Medicaid Payment Mandate - Category 2
                        self.current_claim['federal_medicare_payment_mandate_cat2'] = amt_value
                    
                    elif amt_qualifier == 'ZM':  # Federal Medicare/Medicaid Payment Mandate - Category 3
                        self.current_claim['federal_medicare_payment_mandate_cat3'] = amt_value
                    
                    elif amt_qualifier == 'ZN':  # Federal Medicare/Medicaid Payment Mandate - Category 4
                        self.current_claim['federal_medicare_payment_mandate_cat4'] = amt_value
                    
                    elif amt_qualifier == 'ZO':  # Federal Medicare/Medicaid Payment Mandate - Category 5
                        self.current_claim['federal_medicare_payment_mandate_cat5'] = amt_value
                    
                    elif amt_qualifier == 'I':  # Approved Amount
                        self.current_claim['approved_amount'] = amt_value
                    
                    elif amt_qualifier == 'AU':  # Coverage Amount
                        self.current_claim['coverage_amount'] = amt_value
                    
                    elif amt_qualifier == 'D8':  # Sales Tax
                        self.current_claim['sales_tax_amount'] = amt_value
                    
                    elif amt_qualifier == 'F2':  # Miscellaneous Charges
                        self.current_claim['miscellaneous_charges_amount'] = amt_value
                    
                    elif amt_qualifier == 'NL':  # Non-Covered Charges
                        self.current_claim['non_covered_charges_amount'] = amt_value
                
                # Track last segment for context
                self.last_segment = segment_id



            # Health Care Diagnosis Code
            elif segment_id == 'HI':
                for i in range(1, len(elements)):
                    if elements[i]:
                        diag_info = elements[i].split('>')
                        if len(diag_info) > 1:
                            diag_type = diag_info[0]
                            diag_code = diag_info[1]
                            
                            # Principal Diagnosis
                            if diag_type in ['ABK', 'BK']:
                                self.current_claim['principal_diag_code'] = diag_code
                            # Admitting Diagnosis
                            elif diag_type in ['ABJ', 'BJ']:
                                self.current_claim['admitting_diag_code'] = diag_code
                            # Reason for Visit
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
                                    self.current_claim['condition5_code'] = diag_code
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
            # elif segment_id == 'SV2':
            #     if self.service_lines:
            #         line = self.service_lines[-1]
                    
            #         # Revenue Code
            #         line['line_revenue_code_code'] = elements[1] if len(elements) > 1 else ''
                    
            #         # Parse procedure codes and modifiers
            #         if len(elements) > 2 and elements[2]:
            #             proc_info = elements[2].split('>')
            #             if len(proc_info) > 0:
            #                 line['line_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
            #                 line['line_procedure_modifier1_code'] = proc_info[2] if len(proc_info) > 2 else ''
            #                 line['line_procedure_modifier2_code'] = proc_info[3] if len(proc_info) > 3 else ''
            #                 line['line_procedure_modifier3_code'] = proc_info[4] if len(proc_info) > 4 else ''
            #                 line['line_procedure_modifier4_code'] = proc_info[5] if len(proc_info) > 5 else ''
                    
            #         # Charge Amount
            #         line['line_charge_amount'] = elements[3] if len(elements) > 3 else ''
                    
            #         # Units
            #         line['line_unit_type'] = elements[4] if len(elements) > 4 else ''
            #         line['line_unit_count'] = elements[5] if len(elements) > 5 else ''
                    
            #         # Non-covered amount
            #         line['line_non_covered_amount'] = elements[7] if len(elements) > 7 else ''

            elif segment_id == 'SV2':
                if self.service_lines:
                    line = self.service_lines[-1]
                    
                    # SV201 - Revenue Code
                    line['line_revenue_code'] = elements[1] if len(elements) > 1 else ''
                    
                    # SV202 - Composite Medical Procedure Identifier (parse procedure codes and modifiers)
                    if len(elements) > 2 and elements[2]:
                        proc_info = elements[2].split('>')
                        # Product/Service ID Qualifier (HC, ER, IV, etc.)
                        line['line_product_service_id_qualifier'] = proc_info[0] if len(proc_info) > 0 else ''
                        # Procedure Code
                        line['line_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
                        # Modifiers
                        line['line_procedure_modifier1'] = proc_info[2] if len(proc_info) > 2 else ''
                        line['line_procedure_modifier2'] = proc_info[3] if len(proc_info) > 3 else ''
                        line['line_procedure_modifier3'] = proc_info[4] if len(proc_info) > 4 else ''
                        line['line_procedure_modifier4'] = proc_info[5] if len(proc_info) > 5 else ''
                    
                    # SV203 - Line Item Charge Amount
                    line['line_charge_amount'] = elements[3] if len(elements) > 3 else ''
                    
                    # SV204 - Unit or Basis for Measurement Code
                    line['line_unit_basis_measurement'] = elements[4] if len(elements) > 4 else ''
                    
                    # SV205 - Service Unit Count
                    line['line_service_unit_count'] = elements[5] if len(elements) > 5 else ''
                    
                    # SV206 - Unit Rate
                    line['line_unit_rate'] = elements[6] if len(elements) > 6 else ''
                    
                    # SV207 - Non-Covered Charge Amount
                    line['line_non_covered_charge_amount'] = elements[7] if len(elements) > 7 else ''
                    
                    # SV208 - Emergency Indicator (Y/N)
                    line['line_emergency_indicator'] = elements[8] if len(elements) > 8 else ''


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
                if current_subscriber_level != 'subscriber':  # Other subscriber adjustments
                    adj_group = elements[1] if len(elements) > 1 else ''
                    
                    # Parse up to 3 adjustments (each adjustment has reason code, amount, quantity)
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


###

            # Service Line Adjudication (SVD)
            elif segment_id == 'SVD':
                if self.service_lines:
                    line = self.service_lines[-1]
                    
                    # Payer identifier
                    line['line_adjudication_payer_identifier'] = elements[1] if len(elements) > 1 else ''
                    
                    # Paid amount
                    line['line_adjudication_paid_amount'] = elements[2] if len(elements) > 2 else ''
                    
                    # Procedure code and modifiers
                    if len(elements) > 3 and elements[3]:
                        proc_info = elements[3].split('>')
                        line['line_adjudication_procedure_code'] = proc_info[1] if len(proc_info) > 1 else ''
                        line['line_adjudication_procedure_modifier1'] = proc_info[2] if len(proc_info) > 2 else ''
                        line['line_adjudication_procedure_modifier2'] = proc_info[3] if len(proc_info) > 3 else ''
                        line['line_adjudication_procedure_modifier3'] = proc_info[4] if len(proc_info) > 4 else ''
                        line['line_adjudication_procedure_modifier4'] = proc_info[5] if len(proc_info) > 5 else ''
                    
                    # Quantity
                    line['line_adjudication_quantity'] = elements[5] if len(elements) > 5 else ''
                    
                    # Composite unit
                    line['line_adjudication_composite_unit'] = elements[6] if len(elements) > 6 else ''

            # Medicare Inpatient Adjudication (MIA)
            elif segment_id == 'MIA':
                self.current_claim['medicare_inpatient_covered_days'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['medicare_inpatient_lifetime_psychiatric_days'] = elements[2] if len(elements) > 2 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_amount'] = elements[3] if len(elements) > 3 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_fsp_drg_amount'] = elements[4] if len(elements) > 4 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_hsp_drg_amount'] = elements[5] if len(elements) > 5 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_dsh_drg_amount'] = elements[6] if len(elements) > 6 else ''
                self.current_claim['medicare_inpatient_claim_pps_old_capital_hold_harmless_amount'] = elements[7] if len(elements) > 7 else ''
                self.current_claim['medicare_inpatient_claim_pps_drg_amount'] = elements[8] if len(elements) > 8 else ''
                self.current_claim['medicare_inpatient_claim_pps_drg_outlier_amount'] = elements[9] if len(elements) > 9 else ''
                self.current_claim['medicare_inpatient_claim_indirect_teaching_amount'] = elements[10] if len(elements) > 10 else ''
                self.current_claim['medicare_inpatient_claim_nonpayable_professional_component_amount'] = elements[11] if len(elements) > 11 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_ime_amount'] = elements[12] if len(elements) > 12 else ''
                self.current_claim['medicare_inpatient_claim_payment_amount'] = elements[13] if len(elements) > 13 else ''
                self.current_claim['medicare_inpatient_drg_outlier_stay_count'] = elements[14] if len(elements) > 14 else ''
                self.current_claim['medicare_inpatient_claim_pps_capital_outlier_amount'] = elements[15] if len(elements) > 15 else ''
                self.current_claim['medicare_inpatient_claim_indirect_cost_center_amount'] = elements[16] if len(elements) > 16 else ''
                
                # Remark codes
                self.current_claim['medicare_inpatient_claim_payment_remark_code1'] = elements[17] if len(elements) > 17 else ''
                self.current_claim['medicare_inpatient_claim_payment_remark_code2'] = elements[18] if len(elements) > 18 else ''
                self.current_claim['medicare_inpatient_claim_payment_remark_code3'] = elements[19] if len(elements) > 19 else ''
                self.current_claim['medicare_inpatient_claim_payment_remark_code4'] = elements[20] if len(elements) > 20 else ''
                self.current_claim['medicare_inpatient_claim_payment_remark_code5'] = elements[21] if len(elements) > 21 else ''
                
                self.current_claim['medicare_inpatient_claim_disproportionate_share_amount'] = elements[22] if len(elements) > 22 else ''

            # Medicare Outpatient Adjudication (MOA)
            elif segment_id == 'MOA':
                self.current_claim['medicare_outpatient_reimbursement_rate'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['medicare_outpatient_hcpcs_payable_amount'] = elements[2] if len(elements) > 2 else ''
                
                # Remark codes
                self.current_claim['medicare_outpatient_claim_payment_remark_code1'] = elements[3] if len(elements) > 3 else ''
                self.current_claim['medicare_outpatient_claim_payment_remark_code2'] = elements[4] if len(elements) > 4 else ''
                self.current_claim['medicare_outpatient_claim_payment_remark_code3'] = elements[5] if len(elements) > 5 else ''
                self.current_claim['medicare_outpatient_claim_payment_remark_code4'] = elements[6] if len(elements) > 6 else ''
                self.current_claim['medicare_outpatient_claim_payment_remark_code5'] = elements[7] if len(elements) > 7 else ''
                
                self.current_claim['medicare_outpatient_esrd_payment_amount'] = elements[8] if len(elements) > 8 else ''
                self.current_claim['medicare_outpatient_nonpayable_professional_component_amount'] = elements[9] if len(elements) > 9 else ''

            # File Information / Additional Notes (K3)
            elif segment_id == 'K3':
                # K3 can appear multiple times, store up to 3
                if not self.current_claim.get('claim_note1'):
                    self.current_claim['claim_note1'] = elements[1] if len(elements) > 1 else ''
                elif not self.current_claim.get('claim_note2'):
                    self.current_claim['claim_note2'] = elements[1] if len(elements) > 1 else ''
                elif not self.current_claim.get('claim_note3'):
                    self.current_claim['claim_note3'] = elements[1] if len(elements) > 1 else ''

            # Trace Number (TRN)
            elif segment_id == 'TRN':
                trace_type = elements[1] if len(elements) > 1 else ''
                trace_number = elements[2] if len(elements) > 2 else ''
                trace_company = elements[3] if len(elements) > 3 else ''
                
                # Store up to 2 trace numbers
                if not self.current_claim.get('trace_type_code1'):
                    self.current_claim['trace_type_code1'] = trace_type
                    self.current_claim['trace_number1'] = trace_number
                    self.current_claim['trace_originating_company_identifier1'] = trace_company
                elif not self.current_claim.get('trace_type_code2'):
                    self.current_claim['trace_type_code2'] = trace_type
                    self.current_claim['trace_number2'] = trace_number
                    self.current_claim['trace_originating_company_identifier2'] = trace_company

            # Category of Service (CAT)
            elif segment_id == 'CAT':
                self.current_claim['category_of_service_code'] = elements[1] if len(elements) > 1 else ''

            # Electronic Format Identification (EFI) - for attachments
            elif segment_id == 'EFI':
                self.current_claim['attachment_report_type_code'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['attachment_transmission_code'] = elements[2] if len(elements) > 2 else ''
                self.current_claim['attachment_control_number'] = elements[6] if len(elements) > 6 else ''

            # Property or Entity Identification (NX1) - for equipment/property
            elif segment_id == 'NX1':
                self.current_claim['property_or_entity_identification_code'] = elements[1] if len(elements) > 1 else ''
                self.current_claim['property_or_entity_identification_value'] = elements[2] if len(elements) > 2 else ''

            # Beginning Segment (BGN) - usually for attachments, can be ignored or logged
            elif segment_id == 'BGN':
                pass  # Usually not needed at claim level

            # Binary Data (BIN) - embedded documents, usually not parsed
            elif segment_id == 'BIN':
                pass  # Binary data, typically not extracted to CSV

###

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
            elif segment_id == 'SE':
                # Save the claim with all service lines
                if self.current_claim:
                    # Generate a unique ID
                    self.current_claim['id'] = f"CLM_{len(self.claims) + 1:06d}"
                    
                    # Set filename (you may want to adjust this)
                    self.current_claim['file_name'] = Path(self.input_file).name
                    
                    # If there are service lines, create a record for each
                    if self.service_lines:
                        for line in self.service_lines:
                            claim_copy = self.current_claim.copy()
                            # Add line-specific fields
                            for key, value in line.items():
                                claim_copy[key] = value
                            self.claims.append(claim_copy)
                    else:
                        # No service lines, just add the claim header
                        self.claims.append(self.current_claim)
                
                # Reset for next transaction
                self.reset_claim()
                diagnosis_counter = 1
                procedure_counter = 1
                line_counter = 0
    
    def write_csv(self):
        """Write the parsed claims to CSV"""
        # Define all field names in snake_case order
        fieldnames = [
    'id',
    'transaction_type',
    'file_name',

'transaction_identifier_code',      # ST01 - "837"
'transaction_control_number',       # ST02 - "0001"
'implementation_convention_reference',  # ST03 - "005010X223A2"

'hierarchical_structure_code',              # BHT01 - "0019"
'transaction_set_purpose_code',             # BHT02 - "00"
'originator_application_transaction_id',    # BHT03 - "034773209-0001"
'transaction_set_creation_date',            # BHT04 - "20250508"
'transaction_set_creation_time',            # BHT05 - "130054"
'claim_or_encounter_identifier',            # BHT06 - "CH"

# CLM segment fields  
'claim_identifier',  
'claim_charge_amount',  
'claim_filing_indicator_code',  
'non_institutional_claim_type_code',  
'facility_type_code',  
'claim_frequency_code',  
'bill_type_code',  
'provider_signature_indicator',  
'medicare_assignment_code',  
'benefits_assignment_certification',  
'release_of_information_code',  
'patient_signature_source_code',  
'related_causes_code1',  
'related_causes_code2',  
'related_causes_code3',  
'auto_accident_state_code',  
'country_code',  
'special_program_code',  
'claim_frequency_type_code',  
'delay_reason_code',
    # 'patient_control_number',
    # 'charge_amount',
    # 'facility_code',
    # 'frequency_type_code',
    # 'assignment_participation_code',
    # 'assignment_certification_indicator',
    # 'release_of_information_code',
    # 'delay_reason_code',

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

# Billing Provider HL (Level 20)
'billing_hl_id',
'billing_hl_parent_id',
'billing_hl_level_code',
'billing_hl_child_code',

# Subscriber HL (Level 22)
'subscriber_hl_id',
'subscriber_hl_parent_id',
'subscriber_hl_level_code',
'subscriber_hl_child_code',

# Patient/Dependent HL (Level 23)
'patient_hl_id',
'patient_hl_parent_id',
'patient_hl_level_code',
'patient_hl_child_code',




##############################################################
    'submitter_identification_type',  
    'submitter_identifier',  
    'submitter_last_name_or_org_name',  
    'submitter_first_name',  
    'submitter_middle_name',  
    'receiver_identification_type',  
    'receiver_identifier',  
    'receiver_last_name_or_org_name',  
    'receiver_first_name',  
    'receiver_middle_name',

    'subscriber_claim_submission_reason_code',
    'subscriber_benefits_assignment_certification_indicator',
    'subscriber_patient_signature_source_code',
    'subscriber_provider_agreement_code',
    'subscriber_release_of_information_code',
    'subscriber_claim_filing_indicator_code_oi',

    'other_subscriber_claim_submission_reason_code',
    'other_subscriber_benefits_assignment_certification_indicator',
    'other_subscriber_patient_signature_source_code',
    'other_subscriber_provider_agreement_code',
    'other_subscriber_release_of_information_code',
    'other_subscriber_claim_filing_indicator_code_oi',

#################################################################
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

# Subscriber/Patient Dates
'subscriber_date_of_birth',           # DTP*368 at HL*22
'other_subscriber_date_of_birth',     # DTP*368 at other subscriber
'patient_date_of_birth',              # DTP*368 at HL*23
'subscriber_date_of_death',           # DTP*573
'patient_date_of_death',              # DTP*573

# Claim Level Dates
'discharge_hour',                     # DTP*096
'statement_date_from',                # DTP*434
'statement_date_to',                  # DTP*434
'admission_date_and_hour',            # DTP*435
'received_date',                      # DTP*050
'onset_of_current_illness_date',     # DTP*431
'initial_treatment_date',             # DTP*454
'latest_visit_date',                  # DTP*304
'acute_manifestation_date',           # DTP*453
'accident_date',                      # DTP*439
'last_menstrual_period_date',         # DTP*484
'last_xray_date',                     # DTP*455
'disability_from_date',               # DTP*314
'disability_to_date',                 # DTP*314
'certification_revision_date',        # DTP*360
'certification_date',                 # DTP*297
'begin_therapy_date',                 # DTP*296
'estimated_date_of_birth',            # DTP*481
'most_recent_hemoglobin_date',        # DTP*738
'most_recent_serum_creatinine_date',  # DTP*739

# Service Line Dates
'prescription_date',                  # DTP*471 (in service line dict)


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

# Claim Level AMT
'patient_amount_paid',                      # AMT*F5
'estimated_amount_due',                     # AMT*EAF
'discount_amount',                          # AMT*D
'covered_actual_amount',                    # AMT*A8
'non_covered_estimated_amount',             # AMT*NE
'tax_amount',                               # AMT*T
'total_purchased_service_amount',           # AMT*T2
'postage_claimed_amount',                   # AMT*F4
'medicare_paid_amount_100',                 # AMT*MA
'medicare_paid_amount_80',                  # AMT*MB
'federal_medicare_payment_mandate_cat1',    # AMT*ZK
'federal_medicare_payment_mandate_cat2',    # AMT*ZL
'federal_medicare_payment_mandate_cat3',    # AMT*ZM
'federal_medicare_payment_mandate_cat4',    # AMT*ZN
'federal_medicare_payment_mandate_cat5',    # AMT*ZO
'approved_amount',                          # AMT*I
'coverage_amount',                          # AMT*AU
'sales_tax_amount',                         # AMT*D8
'miscellaneous_charges_amount',             # AMT*F2
'non_covered_charges_amount',               # AMT*NL

# Service Line Level AMT (add to service line dict)
'line_estimated_amount_due',                # AMT*EAF
'line_discount_amount',                     # AMT*D
'line_tax_amount',                          # AMT*T
'line_postage_claimed_amount',              # AMT*F4


# REF segment fields - Claim Level
'patient_control_number',              # EA
'prior_authorization_number',          # G1
'payer_claim_control_number',          # 2U
'billing_type',                        # BLT
'patient_account_number',              # EJ
'original_reference_number',           # F8
'property_casualty_claim_number',      # Y4
'employer_id',                         # EI
'repriced_claim_number',               # 9A
'adjusted_repriced_claim_number',      # 9C
'investigational_device_exemption_number',  # LX
'claim_identifier_transmission_intermediary',  # D9
'medical_record_identification_number',  # X4
'demonstration_project_identifier',    # P4
'care_plan_oversight_number',          # 1J
'referral_number',                     # 9F
'service_authorization_exception_code',  # 4N
'mammography_certification_number',    # EW
'clia_number',                         # X4
'pro_approval_number',                 # G4

# REF segment fields - Subscriber/Patient Level
'subscriber_ssn',                      # SY
'other_subscriber_ssn',                # SY
'patient_ssn',                         # SY

# REF segment fields - Provider Level
'billing_provider_tax_id',             # EI

# REF segment fields - Service Line Level
'line_item_control_number',            # 6R (already in service line dict)


    'discharge_time',
    'admission_date_and_hour',
    'admission_type_code',
    'admission_source_code',
    'patient_status_code',
    #'patient_responsibility_amount',


    'service_authorization_exception_code',
    'referral_number',
    'prior_authorization_number',
    'payer_claim_control_number',
    'clearinghouse_trace_number',
    'repriced_reference_number',
    'adjusted_repriced_reference_number',
    'accident_state',
    'medical_record_number',
    'demonstration_project_identifier',
    'note',
    'billing_note',
    'principal_diag_code',
    'admitting_diag_code',
    'reason_for_visit_diag1_code',
    'reason_for_visit_diag2_code',
    'reason_for_visit_diag3_code',
    'external_cause_of_injury_diag1_code',
    'external_cause_of_injury_diag2_code',
    'external_cause_of_injury_diag3_code',
    'drg_code',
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

# Service Line fields (in service line dict)
'line_revenue_code',                    # SV201
'line_product_service_id_qualifier',    # SV202-1 (HC, ER, IV, etc.)
'line_procedure_code',                  # SV202-2
'line_procedure_modifier1',             # SV202-3
'line_procedure_modifier2',             # SV202-4
'line_procedure_modifier3',             # SV202-5
'line_procedure_modifier4',             # SV202-6
'line_charge_amount',                   # SV203
'line_unit_basis_measurement',          # SV204 (UN, MJ, etc.)
'line_service_unit_count',              # SV205
'line_unit_rate',                       # SV206
'line_non_covered_charge_amount',       # SV207
'line_emergency_indicator',             # SV208 (Y/N)

    'line_unit_type',
    'line_unit_count',
    'line_non_covered_amount',
    'line_service_date_from',
    'line_service_date_to',
    'line_repriced_reference_number',
    'line_adjusted_repriced_reference_number',
    'line_service_tax_amount',
    'line_facility_tax_amount',
    'line_third_party_note',
    'line_drug_code',
    'line_drug_quantity',
    'line_drug_unit_type',
    'line_prescription_number',
    'line_attachment1_report_type_code',
    'line_attachment1_report_transmission_code',
    'line_attachment1_control_number',
    'line_attachment2_report_type_code',

#####
'line_adjudication_payer_identifier',  
'line_adjudication_paid_amount',  
'line_adjudication_procedure_code',  
'line_adjudication_procedure_modifier1',  
'line_adjudication_procedure_modifier2',  
'line_adjudication_procedure_modifier3',  
'line_adjudication_procedure_modifier4',  
'line_adjudication_quantity',  
'line_adjudication_composite_unit',

'medicare_inpatient_covered_days',  
'medicare_inpatient_lifetime_psychiatric_days',  
'medicare_inpatient_claim_pps_capital_amount',  
'medicare_inpatient_claim_pps_capital_fsp_drg_amount',  
'medicare_inpatient_claim_pps_capital_hsp_drg_amount',  
'medicare_inpatient_claim_pps_capital_dsh_drg_amount',  
'medicare_inpatient_claim_pps_old_capital_hold_harmless_amount',  
'medicare_inpatient_claim_pps_drg_amount',  
'medicare_inpatient_claim_pps_drg_outlier_amount',  
'medicare_inpatient_claim_indirect_teaching_amount',  
'medicare_inpatient_claim_nonpayable_professional_component_amount',  
'medicare_inpatient_claim_pps_capital_ime_amount',  
'medicare_inpatient_claim_payment_amount',  
'medicare_inpatient_drg_outlier_stay_count',  
'medicare_inpatient_claim_pps_capital_outlier_amount',  
'medicare_inpatient_claim_indirect_cost_center_amount',  
'medicare_inpatient_claim_payment_remark_code1',  
'medicare_inpatient_claim_payment_remark_code2',  
'medicare_inpatient_claim_payment_remark_code3',  
'medicare_inpatient_claim_payment_remark_code4',  
'medicare_inpatient_claim_payment_remark_code5',  
'medicare_inpatient_claim_disproportionate_share_amount',  
  
'medicare_outpatient_reimbursement_rate',  
'medicare_outpatient_hcpcs_payable_amount',  
'medicare_outpatient_claim_payment_remark_code1',  
'medicare_outpatient_claim_payment_remark_code2',  
'medicare_outpatient_claim_payment_remark_code3',  
'medicare_outpatient_claim_payment_remark_code4',  
'medicare_outpatient_claim_payment_remark_code5',  
'medicare_outpatient_esrd_payment_amount',  
'medicare_outpatient_nonpayable_professional_component_amount',  
  
'claim_note1',  
'claim_note2',  
'claim_note3',  
  
'trace_type_code1',  
'trace_number1',  
'trace_originating_company_identifier1',  
'trace_type_code2',  
'trace_number2',  
'trace_originating_company_identifier2',  
  
'category_of_service_code',  
  
'attachment_report_type_code',  
'attachment_transmission_code',  
'attachment_control_number',  
  
'property_or_entity_identification_code',  
'property_or_entity_identification_value',

#####

    'patient_identification_type',
    'patient_identifier',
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
        print("Usage: python edi_to_csv.py input_file.edi output_file.csv")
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
    except Exception as e:
        print(f"Error processing file: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    main()