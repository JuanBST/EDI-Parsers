import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import os
import subprocess
import platform
import shutil
import tempfile
import sys
from datetime import datetime

def get_resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    
    return os.path.join(base_path, relative_path)

def get_python_executable():
    """Get the correct Python executable path"""
    if getattr(sys, 'frozen', False):
        # Running as executable
        return None
    else:
        # Running as script
        return sys.executable

# Import parser functions
try:
    # Add the EDI_Parsers directory to Python path
    parsers_dir = get_resource_path("EDI_Parsers")
    if parsers_dir not in sys.path:
        sys.path.insert(0, parsers_dir)
    
    from EDI_Parsers.parser_835 import parse_835_file
    from EDI_Parsers.parser_837p import parse_837p_file
    from EDI_Parsers.parser_837i import parse_837i_file
    from EDI_Parsers.unify_csv import unify_csv_files
    PARSERS_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Could not import parser functions: {e}")
    PARSERS_AVAILABLE = False

class EDIConverterApp:
    def __init__(self, root):
        self.root = root
        self.root.title("EDI to CSV Converter")
        self.root.geometry("600x800")
        
        # Initialize variables
        self.input_path = None
        self.output_path = None
        self.detected_extension = ".edi"
        
        # Create main frame with padding
        main_frame = ttk.Frame(root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Configure main_frame grid
        main_frame.columnconfigure(0, weight=1)
        
        current_row = 0
        
        # Parser selection frame
        parser_frame = ttk.LabelFrame(main_frame, text="Parser Selection", padding="10")
        parser_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E), pady=(0, 15))
        parser_frame.columnconfigure(0, weight=1)
        
        # Parser dropdown
        self.parser_var = tk.StringVar()
        parser_options = ['All', '835 Parser', '837P Parser', '837I Parser']
        parser_dropdown = ttk.Combobox(parser_frame, textvariable=self.parser_var, values=parser_options, state='readonly', width=40)
        parser_dropdown.grid(row=0, column=0, padx=5, pady=5)
        parser_dropdown.set("All")
        
        current_row += 1
        
        # Input frame
        input_frame = ttk.LabelFrame(main_frame, text="Input Folder", padding="10")
        input_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E), pady=(0, 15))
        input_frame.columnconfigure(0, weight=1)
        
        ttk.Button(input_frame, text="Select Input Folder", command=self.select_input_folder).grid(row=0, column=0, padx=5, pady=5)
        
        self.input_label = ttk.Label(input_frame, text="No folder selected", foreground="gray")
        self.input_label.grid(row=1, column=0, padx=5, pady=(0, 5), sticky=(tk.W, tk.E))
        
        current_row += 1
        
        # Output frame
        output_frame = ttk.LabelFrame(main_frame, text="Output Folder", padding="10")
        output_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E), pady=(0, 15))
        output_frame.columnconfigure(0, weight=1)
        
        ttk.Button(output_frame, text="Select Output Folder", command=self.select_output_folder).grid(row=0, column=0, padx=5, pady=5)
        
        self.output_label = ttk.Label(output_frame, text="No folder selected", foreground="gray")
        self.output_label.grid(row=1, column=0, padx=5, pady=(0, 5), sticky=(tk.W, tk.E))
        
        current_row += 1
        
        # Options frame
        options_frame = ttk.LabelFrame(main_frame, text="Options", padding="10")
        options_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E), pady=(0, 15))
        
        # Checkbox variables
        self.combine_files_var = tk.BooleanVar()
        self.remove_phi_var = tk.BooleanVar()
        
        # Checkboxes
        combine_check = ttk.Checkbutton(options_frame, text="Combine files into single CSV", variable=self.combine_files_var)
        combine_check.grid(row=0, column=0, sticky=tk.W, padx=5, pady=2)
        
        phi_check = ttk.Checkbutton(options_frame, text="Remove PHI (Personal Health Information)", variable=self.remove_phi_var)
        phi_check.grid(row=1, column=0, sticky=tk.W, padx=5, pady=2)
        
        current_row += 1
        
        # Preview frame
        preview_frame = ttk.LabelFrame(main_frame, text="Preview Folder Content", padding="10")
        preview_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 15))
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(1, weight=1)
        main_frame.rowconfigure(current_row, weight=1)
        
        # Preview button and Convert button on same line
        button_frame = ttk.Frame(preview_frame)
        button_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        button_frame.columnconfigure(0, weight=1)
        
        ttk.Button(button_frame, text="Preview Folder Content", command=self.preview_folder_content).pack(side=tk.LEFT, padx=(0, 10))
        self.convert_button = ttk.Button(button_frame, text="Run Parser / Convert", command=self.convert)
        self.convert_button.pack(side=tk.RIGHT)
        
        # Preview text area
        preview_text_frame = ttk.Frame(preview_frame)
        preview_text_frame.grid(row=1, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 5))
        preview_text_frame.columnconfigure(0, weight=1)
        preview_text_frame.rowconfigure(0, weight=1)
        
        self.preview_text = tk.Text(preview_text_frame, height=12, wrap=tk.WORD)
        preview_scrollbar = ttk.Scrollbar(preview_text_frame, orient=tk.VERTICAL, command=self.preview_text.yview)
        self.preview_text.configure(yscrollcommand=preview_scrollbar.set)
        
        self.preview_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        preview_scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        
        current_row += 1
        
        # Progress frame
        progress_frame = ttk.Frame(main_frame)
        progress_frame.grid(row=current_row, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        progress_frame.columnconfigure(0, weight=1)
        
        # Progress bar
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=(0, 0))
        
        current_row += 1
        
        # Status bar
        self.status_var = tk.StringVar()
        self.status_var.set("Ready - Select input and output folders to begin")
        status_bar = ttk.Label(main_frame, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W)
        status_bar.grid(row=current_row, column=0, sticky=(tk.W, tk.E))

    def detect_edi_file_type(self, file_path):
        """Detect if a file is 835, 837P, or 837I by examining content"""
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read(3000)  # Read more content for better detection
                
                # Check for EDI format first
                if not (content.startswith('ISA') or content.lstrip().startswith('ISA')):
                    return None
                
                # Look for specific segments that indicate file type
                if 'ST*835' in content:
                    return '835'
                elif 'ST*837' in content:
                    # Check for Professional vs Institutional using multiple methods
                    
                    # Method 1: Implementation Guide versions (most reliable)
                    if '004010X098' in content or 'X098' in content:
                        return '837P'  # Professional
                    elif '004010X096' in content or 'X096' in content:
                        return '837I'  # Institutional
                    
                    # Method 2: Look for institutional-specific indicators
                    institutional_indicators = [
                        'SV2*',  # Institutional service line
                        'SV3*',  # Dental service line (also institutional)
                        'TOB*',  # Type of Bill (UB04 specific)
                        'REV*',  # Revenue code (institutional)
                        'DTP*454*',  # Initial treatment date (institutional)
                        'DTP*434*',  # Statement period start (UB04)
                        'DTP*435*',  # Statement period end (UB04)
                        'CL1*',   # Institutional claim code
                        'PWK*OZ*',  # UB04 attachment
                        'HI*BF*', # Institutional diagnosis code
                        'NM1*77*', # Attending physician (institutional)
                        'NM1*72*', # Principal care physician (institutional)
                    ]
                    
                    # Method 3: Look for professional-specific indicators  
                    professional_indicators = [
                        'SV1*',  # Professional service line
                        'PRV*BI*PXC',  # Billing provider taxonomy
                        'PRV*AT*PXC',  # Attending provider taxonomy
                        'PWK*CT*',     # CMS-1500 attachment
                        'NM1*DQ*',     # Ordering physician (more common in professional)
                        'REF*1G*',     # Prior authorization (more common in professional)
                    ]
                    
                    # Count indicators
                    institutional_count = sum(1 for indicator in institutional_indicators if indicator in content)
                    professional_count = sum(1 for indicator in professional_indicators if indicator in content)
                    
                    # Make determination based on indicators
                    if institutional_count > 0 and institutional_count >= professional_count:
                        return '837I'  # Institutional
                    elif professional_count > 0 and professional_count > institutional_count:
                        return '837P'  # Professional
                    
                    # Method 4: Fallback - look at NM1 segments and overall structure
                    # Institutional claims often have facility related NM1 segments
                    if 'NM1*77*' in content or 'NM1*72*' in content:  # Attending/Principal care physician
                        return '837I'
                    elif 'NM1*DQ*' in content:  # Ordering physician (more professional)
                        return '837P'
                    
                    # Method 5: Final fallback - look for claim structure patterns
                    # SV2 means its definitely institutional
                    if 'SV2*' in content:
                        return '837I'
                    # SV1 and no SV2 its likely professional
                    elif 'SV1*' in content:
                        return '837P'
                    
                    print(f"Warning: Could not determine if {file_path} is 837P or 837I")
                    return '837P'  # Conservative default
                
                # If we can't determine from segments, default to 835
                return '835'
                
        except Exception as e:
            print(f"Error detecting file type for {file_path}: {e}")
            return None

    def is_edi_file(self, file_path):
        """Check if a file with no extension is in EDI format by examining content"""
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                # Read first few lines to check for EDI format
                content = f.read(200)  # Read first 200 characters
                
                # EDI files typically start with ISA (Interchange Control Header) and use specific delimiters
                if content.startswith('ISA') and ('~' in content or '|' in content):
                    return True
                    
                # Some EDI files might have leading whitespace
                content_stripped = content.lstrip()
                if content_stripped.startswith('ISA') and ('~' in content_stripped or '|' in content_stripped):
                    return True
                    
                return False
        except Exception:
            return False

    def select_input_folder(self):
        """Select a folder containing EDI files or CSV files for processing"""
        folder_path = filedialog.askdirectory(title="Select Input Folder")
        
        if folder_path:
            self.input_path = folder_path
            self.input_label.config(text=folder_path, foreground="black")
            self.status_var.set("Input folder selected - Click 'Preview Folder Content' to analyze files")
            
            # Clear preview text
            self.preview_text.delete(1.0, tk.END)
            self.preview_text.insert(1.0, "Click 'Preview Folder Content' to analyze the selected folder")

    def select_output_folder(self):
        """Select output folder where converted files will be saved"""
        folder_path = filedialog.askdirectory(title="Select Output Folder")
        
        if folder_path:
            self.output_path = folder_path
            
            # Check if folder is writable
            try:
                test_file = os.path.join(folder_path, "test_write.tmp")
                with open(test_file, 'w') as f:
                    f.write("test")
                os.remove(test_file)
                
                self.output_label.config(text=folder_path, foreground="black")
                self.status_var.set("Output folder selected and verified as writable")
                
            except Exception as e:
                self.output_label.config(text=f"{folder_path} (Warning: May not be writable)", foreground="red")
                self.status_var.set("Warning: Output folder may not be writable")

    def preview_folder_content(self):
        """Preview and analyze the content of the selected input folder"""
        if not self.input_path:
            messagebox.showerror("Error", "Please select an input folder first.")
            return
        
        self.preview_text.delete(1.0, tk.END)

        try:
            files = os.listdir(self.input_path)
            
            # Auto-detect different file types
            edi_files = [f for f in files if f.lower().endswith('.edi')]
            txt_files = [f for f in files if f.lower().endswith('.txt')]
            edidata_files = [f for f in files if f.lower().endswith('.edidata')]
            csv_files = [f for f in files if f.lower().endswith('.csv')]
            
            # Check files with no extension for EDI format
            no_ext_edi_files = []
            for file in files:
                if '.' not in file and os.path.isfile(os.path.join(self.input_path, file)):
                    if self.is_edi_file(os.path.join(self.input_path, file)):
                        no_ext_edi_files.append(file)
            
            # Combine all EDI files
            all_edi_files = edi_files + txt_files + edidata_files + no_ext_edi_files
            
            # Build preview content
            preview_content = f"FOLDER ANALYSIS\n"
            preview_content += f"=" * 27 + "\n"
            preview_content += f"Folder: {self.input_path}\n"
            preview_content += f"Total Files: {len(files)}\n\n"
            
            # List all files
            for filename in files:
                preview_content += f"{filename}\n"
            
            # Set detected extension for processing
            if edi_files:
                self.detected_extension = ".edi"
            elif edidata_files:
                self.detected_extension = ".edidata"
            elif txt_files:
                self.detected_extension = ".txt"
            elif no_ext_edi_files:
                self.detected_extension = ""
            else:
                self.detected_extension = ".edi"
            
            self.preview_text.insert(1.0, preview_content)
            self.status_var.set(f"Folder analyzed: {len(all_edi_files)} EDI files found")
            
        except Exception as e:
            self.preview_text.insert(1.0, f"Error analyzing folder:\n{str(e)}")
            self.status_var.set("Error analyzing folder")

    def reset_progress_and_status(self):
        """Reset progress bar and status after completion"""
        self.progress_var.set(0)
        self.status_var.set("Ready - Select input and output folders to begin")
        self.preview_text.delete(1.0, tk.END)
        self.preview_text.insert(1.0, "Click 'Preview Folder Content' to analyze the selected folder")

    def convert(self):
        """Main conversion logic"""
        if not self.input_path:
            messagebox.showerror("Error", "Please select an input folder first.")
            return
            
        if not self.output_path:
            messagebox.showerror("Error", "Please select an output folder first.")
            return
        
        if not PARSERS_AVAILABLE:
            messagebox.showerror("Error", "Parser modules not available. Please check your installation.")
            return
        
        # Reset progress bar
        self.progress_var.set(0)
        self.root.update()
        
        try:
            parser_type = self.parser_var.get()
            
            # Count EDI files
            edi_files = []
            for file in os.listdir(self.input_path):
                file_path = os.path.join(self.input_path, file)
                if os.path.isfile(file_path):
                    # Check for different EDI file types
                    if (file.lower().endswith('.edi') or 
                        file.lower().endswith('.txt') or 
			file.lower().endswith('.bak') or 
                        file.lower().endswith('.edidata')):
                        edi_files.append(file)
                    elif '.' not in file:  # No extension - validate EDI format
                        if self.is_edi_file(file_path):
                            edi_files.append(file)
            
            if len(edi_files) == 0:
                messagebox.showerror("Error", f"No EDI files found in input folder.")
                return
            
            # Check if user wants to combine files
            if self.combine_files_var.get():
                self.run_unified_conversion(parser_type, edi_files)
            else:
                self.run_separate_conversion(parser_type, edi_files)
                        
        except Exception as e:
            messagebox.showerror("Conversion Error", f"An error occurred during conversion:\n{str(e)}")
            self.status_var.set("Conversion failed")
            self.progress_var.set(0)

    def run_separate_conversion(self, parser_type, edi_files):
        """Convert files separately"""
        if parser_type == "All":
            self.run_auto_detect_conversion(edi_files, separate=True)
        else:
            if len(edi_files) == 1:
                self.run_single_conversion(parser_type, edi_files)
            else:
                self.run_batch_conversion(parser_type, edi_files)

    def run_unified_conversion(self, parser_type, edi_files):
        """Convert files and unify them"""
        if parser_type == "All":
            self.run_auto_detect_conversion(edi_files, separate=False)
        else:
            self.run_batch_then_unify_conversion(parser_type, edi_files)

    def run_auto_detect_conversion(self, edi_files, separate=True):
        """Convert files with auto detection of file types"""
        self.status_var.set("Auto detecting file types and converting...")
        self.progress_var.set(10)
        self.root.update()
        
        # Group files by detected type
        file_groups = {'835': [], '837P': [], '837I': []}
        
        for filename in edi_files:
            file_path = os.path.join(self.input_path, filename)
            detected_type = self.detect_edi_file_type(file_path)
            if detected_type and detected_type in file_groups:
                file_groups[detected_type].append(filename)
        
        converted_files = []
        total_groups = sum(1 for files in file_groups.values() if files)
        current_group = 0
        
        for edi_type, files in file_groups.items():
            if not files:
                continue
                
            current_group += 1
            parser_name = f"{edi_type} Parser"
            
            self.status_var.set(f"Processing {edi_type} files ({current_group}/{total_groups})...")
            base_progress = 20 + (60 * (current_group - 1) / total_groups)
            self.progress_var.set(base_progress)
            self.root.update()
            
            if separate:
                # Convert each file separately
                for i, filename in enumerate(files):
                    progress = base_progress + (40 * (i + 1) / len(files) / total_groups)
                    self.progress_var.set(progress)
                    self.status_var.set(f"Converting {edi_type} file {i+1} of {len(files)}: {filename}")
                    self.root.update()
                    
                    result = self.run_single_file_conversion(parser_name, filename)
                    if result:
                        converted_files.append(result)
            else:
                # Convert to temp then unify by type
                temp_dir = tempfile.mkdtemp()
                try:
                    # Convert files to temp directory
                    for i, filename in enumerate(files):
                        self.status_var.set(f"Converting {edi_type} file {i+1} of {len(files)}: {filename}")
                        self.root.update()
                        self.run_single_file_conversion_to_temp(parser_name, filename, temp_dir)
                    
                    # Unify files of this type
                    if os.listdir(temp_dir):
                        unified_file = self.unify_temp_files(temp_dir, edi_type, len(files))
                        if unified_file:
                            converted_files.append(unified_file)
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
        
        self.progress_var.set(100)
        self.root.update()
        
        if converted_files:
            self.status_var.set(f"Conversion completed: {len(converted_files)} files created")
            file_list = "\n".join(converted_files)
            messagebox.showinfo("Success", f"Conversion completed!\n\nFiles created:\n{file_list}")
            self.reset_progress_and_status()
        else:
            raise Exception("No files were successfully converted")

    def run_single_file_conversion(self, parser_type, filename):
        """Convert a single file and return output filename"""
        input_file = os.path.join(self.input_path, filename)
        
        # Create output filename
        base_name = os.path.splitext(filename)[0] if '.' in filename else filename
        parser_short = parser_type.split()[0]
        output_filename = f"{base_name}_{parser_short}_parsed.csv"
        output_file = os.path.join(self.output_path, output_filename)
        
        try:
            # Call the correct parser function directly
            if parser_type == "835 Parser":
                success = parse_835_file(input_file, output_file)
            elif parser_type == "837P Parser":
                success = parse_837p_file(input_file, output_file)
            elif parser_type == "837I Parser":
                success = parse_837i_file(input_file, output_file)
            else:
                print(f"Error: Unknown parser type: {parser_type}")
                return None
            
            if success:
                print(f"Successfully converted: {filename} -> {output_filename}")
                return output_filename
            else:
                print(f"Failed to convert: {filename}")
                return None
                
        except Exception as e:
            print(f"Error converting {filename}: {e}")
            return None

    def run_single_file_conversion_to_temp(self, parser_type, filename, temp_dir):
        """Convert a single file to temp directory"""
        input_file = os.path.join(self.input_path, filename)
        
        # Create output filename for temp
        base_name = os.path.splitext(filename)[0] if '.' in filename else filename
        output_filename = f"{base_name}.csv"
        output_file = os.path.join(temp_dir, output_filename)
        
        try:
            # Call the correct parser function directly
            if parser_type == "835 Parser":
                return parse_835_file(input_file, output_file)
            elif parser_type == "837P Parser":
                return parse_837p_file(input_file, output_file)
            elif parser_type == "837I Parser":
                return parse_837i_file(input_file, output_file)
            else:
                print(f"Error: Unknown parser type: {parser_type}")
                return False
                
        except Exception as e:
            print(f"Error converting {filename} to temp: {e}")
            return False

    def unify_temp_files(self, temp_dir, edi_type, file_count):
        """Unify files in temp directory"""
        timestamp = datetime.now().strftime("%Y%m%d%H%M")
        unified_filename = f"unified_{edi_type}_parsed_on_{timestamp}_from_{file_count}_files.csv"
        output_file = os.path.join(self.output_path, unified_filename)
        
        try:
            success = unify_csv_files(temp_dir, output_file)
            if success:
                return unified_filename
            else:
                print("Error unifying files")
                return None
                
        except Exception as e:
            print(f"Error unifying files: {e}")
            return None

    # Keep existing methods
    def run_single_conversion(self, parser_type, edi_files):
        """Convert a single EDI file"""
        self.status_var.set("Converting single file...")
        self.progress_var.set(25)
        self.root.update()
        
        result = self.run_single_file_conversion(parser_type, edi_files[0])
        
        self.progress_var.set(100)
        self.root.update()
        
        if result:
            self.status_var.set(f"Conversion completed: {result}")
            messagebox.showinfo("Success", f"File converted successfully!\nOutput: {result}")
            self.reset_progress_and_status()
        else:
            raise Exception("Parser failed")

    def run_batch_conversion(self, parser_type, edi_files):
        """Convert multiple EDI files to separate CSV files"""
        self.status_var.set("Converting multiple files...")
        converted_files = []
        
        for i, filename in enumerate(edi_files):
            progress = 20 + (60 * (i + 1) / len(edi_files))
            self.progress_var.set(progress)
            self.status_var.set(f"Converting file {i+1} of {len(edi_files)}: {filename}")
            self.root.update()
            
            result = self.run_single_file_conversion(parser_type, filename)
            if result:
                converted_files.append(result)
        
        self.progress_var.set(100)
        self.root.update()
        
        if converted_files:
            self.status_var.set(f"Batch conversion completed: {len(converted_files)} files converted")
            file_list = "\n".join(converted_files)
            messagebox.showinfo("Success", f"Conversion completed!\n\nFiles created:\n{file_list}")
            self.reset_progress_and_status()
        else:
            raise Exception("No files were successfully converted")

    def run_batch_then_unify_conversion(self, parser_type, edi_files):
        """Convert multiple EDI files and then unify them into a single CSV"""
        temp_dir = tempfile.mkdtemp()
        
        try:
            self.status_var.set("Converting files to temporary location...")
            self.progress_var.set(10)
            self.root.update()
            
            # Convert files to temp directory
            for i, filename in enumerate(edi_files):
                progress = 10 + (40 * (i + 1) / len(edi_files))
                self.progress_var.set(progress)
                self.status_var.set(f"Converting file {i+1} of {len(edi_files)}: {filename}")
                self.root.update()
                
                self.run_single_file_conversion_to_temp(parser_type, filename, temp_dir)
            
            self.progress_var.set(60)
            self.status_var.set("Unifying CSV files...")
            self.root.update()
            
            # Unify files
            parser_short = parser_type.split()[0]
            unified_filename = self.unify_temp_files(temp_dir, parser_short, len(edi_files))
            
            self.progress_var.set(100)
            self.root.update()
            
            if unified_filename:
                self.status_var.set("Unified conversion completed")
                messagebox.showinfo("Success", f"Files converted and unified successfully!\nOutput: {unified_filename}")
                self.reset_progress_and_status()
            else:
                raise Exception("CSV unification failed")
                
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    root = tk.Tk()
    app = EDIConverterApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()