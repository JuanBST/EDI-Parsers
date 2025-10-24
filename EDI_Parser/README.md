# EDI Parser Suite

## Overview

A comprehensive Electronic Data Interchange (EDI) parsing solution that converts healthcare claim files (835, 837P, 837I) into CSV format. Built with a user friendly GUI interface, this application streamlines the process of converting EDI files into accessible and readable data for analysis and reporting.

## Features

### **Multi-Format Support**
- **835 (Healthcare Claim Payment/Advice)**: Payment remittance files
- **837P (Professional Healthcare Claims)**: Physician and professional service claims  
- **837I (Institutional Healthcare Claims)**: Hospital and facility claims

### **Intelligent Processing**
- **Auto-Detection**: Automatically identifies EDI file types (835, 837P, 837I)
- **Batch Processing**: Convert multiple files simultaneously
- **File Unification**: Combine multiple parsed files into unified CSV outputs
- **Flexible Input**: Supports .edi, .txt, .edidata, and extensionless EDI files

### **User-Friendly Interface**
- **GUI Application**: Tkinter-based interface
- **Progress Tracking**: Realtime conversion progress with status updates
- **File Preview**: Analyze folder contents before processing

### **Data Quality & Standards**
- **EDI Compliance**: Adheres to X12 EDI transaction standards
- **Comprehensive Field Mapping**: Extracts all standard EDI segments and elements
- **Date Normalization**: Converts EDI date formats to standard ISO format

## Installation

### Prerequisites
Ensure Python 3.7+ is installed on your system.

### Setup
1. **Clone or download** the project files to your local machine
2. **Navigate** to the project directory


## Usage

### GUI Application 

1. **Launch the application**:
   - Launch the .exe file

2. **Select Parser Type**:
   - Choose "All" for auto-detection
   - Select specific parser (835, 837P, 837I) for known file types

3. **Configure Input/Output**:
   - **Input Folder**: Select folder containing EDI files
   - **Output Folder**: Choose destination for CSV files

4. **Set Options**:
   - **Combine files**: Merge multiple files of same type into unified CSV
   - **Remove PHI**: Strip Personal Health Information (future implementation)

5. **Process Files**:
   - Click "Preview Folder Content" to analyze input files
   - Click "Run Parser / Convert" to start conversion

## Output Format

### CSV Structure
Each parser generates CSV files with comprehensive field extraction:

- **835 Files**: ~880 fields including payment details, adjustments, and payer information
- **837P Files**: ~1100+ fields covering professional claim details, providers, and services
- **837I Files**: ~1100+ fields for institutional claims, facilities, and procedures

### File Naming Convention
- **Individual Files**: `{filename}_{parser_type}_parsed.csv`
- **Unified Files**: `unified_{type}_parsed_on_{timestamp}_from_{count}_files.csv`

## Architecture

```
EDI_PARSER/
______ edi_converter_app.py          # Main GUI application
______ EDI_Parsers/                  # Parser modules
|_________ parser_835.py            # 835 Payment/Advice parser
|_________ parser_837p.py           # 837P Professional claims parser
|_________ parser_837i.py           # 837I Institutional claims parser
|_________ unify_csv.py            # CSV unification utility
______ EDI Parser App.exe          # Packaged executable file (Run this)
______ README.md                   # Documentation
```

### Core Components

1. **GUI Controller** (`edi_converter_app.py`)
   - File management and user interface
   - Auto-detection 
   - Progress tracking and error handling

2. **Parsers** (`EDI_Parsers/`)
   - Segment by segment EDI parsing
   - Field extraction and mapping
   - Data validation

3. **Unification** (`unify_csv.py`)
   - Header consolidation across multiple files
   - Memory efficient streaming concatenation

## Technical Specifications

### EDI Compliance
- **Standards**: X12 Version 4010 and 5010
- **Transaction Sets**: 835, 837P, 837I
- **Delimiters**: Auto detection of segment, element, and component separators

### Performance Characteristics
- **File Size**: Tested with files up to 100MB
- **Memory Usage**: Streaming processing for large files
- **Processing Speed**: ~1-5MB per minute (varies by complexity)

### Error Handling
- **Validation**: File format verification before processing
- **Recovery**: Graceful handling of malformed segments
- **Reporting**: Detailed error logs with line-by-line tracking

## Supported EDI Segments

### Common Segments (All Types)
- **ISA/GS/ST**: Interchange and transaction headers
- **HL**: Hierarchical levels for entity relationships  
- **NM1**: Entity name and identification
- **N3/N4**: Address information
- **REF**: Reference identification
- **DTM**: Date/time periods

### 835-Specific Segments
- **BPR**: Financial information
- **TRN**: Trace numbers
- **CLP**: Claim payment information
- **SVC**: Service payment information
- **CAS**: Claim/service adjustments

### 837P/837I-Specific Segments  
- **CLM**: Claim information
- **SBR**: Subscriber information
- **DMG**: Demographics
- **HI**: Health care diagnosis/procedure codes
- **SV1/SV2**: Service line information

## Troubleshooting

### Common Issues

1. **"No EDI files found"**
   - Verify input folder contains .edi, .txt, or .edidata files
   - Check that files start with "ISA" (EDI interchange header)

2. **"Output folder not writable"**
   - Ensure you have write permissions to the output directory
   - Try selecting a different output location

3. **"Parser failed" errors**
   - Check that EDI file is properly formatted
   - Verify file is complete (ends with IEA segment)
   - Review error logs for specific parsing issues

### Performance Tips

- **Large files**: Use "Combine files" option to reduce I/O overhead
- **Memory issues**: Process files individually rather than in batch
- **Speed**: Close other applications when processing very large files

**Note**: This application is designed for healthcare data processing. Ensure compliance with HIPAA and other relevant regulations when handling patient data.