import streamlit as st
import json
import subprocess
import tempfile
import os
import shutil
from google import genai
from google.genai import types

st.set_page_config(page_title="ERPNext to FHIR Shorthand (FSH) Converter", layout="wide")

st.title("ERPNext to FHIR Shorthand (FSH) Converter")
st.markdown("""
This app converts ERPNext JSON data to FHIR Shorthand (FSH) using the logic of a FHIR Consultant.
It focuses on R4 Resources, specifically **Patient, Practitioner, and Encounter**.
It also validates the generated FSH using **SUSHI**.
""")

# Sidebar for configuration
with st.sidebar:
    st.header("Configuration")
    api_key = st.text_input("Gemini API Key", type="password", help="Enter your Google Gemini API Key")
    model_choice = st.selectbox("Model", ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-1.5-flash", "gemini-1.5-pro", "Custom"])
    if model_choice == "Custom":
        model_name = st.text_input("Custom Model Name", value="gemini-2.0-flash")
    else:
        model_name = model_choice

# Main layout
col1, col2 = st.columns(2)

with col1:
    st.subheader("Input ERPNext JSON")
    erpnext_json = st.text_area("Paste your JSON here", height=400, placeholder='{"doctype": "Patient", "patient_name": "John Doe", ...}')
    
    generate_btn = st.button("Generate & Validate FSH", type="primary", use_container_width=True)

with col2:
    st.subheader("FSH Output & Validation")
    output_placeholder = st.empty()

def generate_fsh(api_key, model_name, input_json):
    client = genai.Client(api_key=api_key)
    
    system_instruction = """
You are an expert FHIR Consultant specializing in mapping healthcare data to FHIR R4 resources using FHIR Shorthand (FSH).
Your task is to take an input JSON from an ERPNext system and convert it into valid FSH instances.
Pay special attention to these doctypes: Patient, Practitioner, Encounter, and customized encounters.
Rules:
1. Use valid FSH syntax for FHIR R4.
2. Start instances with `Instance: <Name>` followed by `InstanceOf: <ResourceType>`.
3. Map fields logically. For example, ERPNext `patient_name` might map to `name.given` and `name.family`.
4. Your response MUST contain ONLY the FSH code. Do not wrap it in markdown code blocks (```fsh). Just output the raw FSH text. Do not provide explanations.
    """
    
    prompt = f"Convert the following ERPNext JSON to FSH:\n\n{input_json}"
    
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.2,
            ),
        )
        # Clean up if the LLM accidentally included markdown code blocks
        fsh_text = response.text.strip()
        if fsh_text.startswith("```"):
            lines = fsh_text.splitlines()
            if len(lines) > 2:
                fsh_text = "\\n".join(lines[1:-1])
        return fsh_text
    except Exception as e:
        st.error(f"Error generating FSH: {e}")
        return None

def validate_with_sushi(fsh_content):
    # Create a temporary directory
    temp_dir = tempfile.mkdtemp()
    
    try:
        # Create a sushi-config.yaml
        config_content = '''
id: erpnext.to.fhir.test
canonical: http://example.org/erpnext-to-fhir
name: ERPNextToFHIRTest
status: draft
version: 0.1.0
fhirVersion: 4.0.1
        '''
        with open(os.path.join(temp_dir, "sushi-config.yaml"), "w") as f:
            f.write(config_content.strip())
            
        # Create input directory and FSH file
        input_dir = os.path.join(temp_dir, "input", "fsh")
        os.makedirs(input_dir)
        fsh_path = os.path.join(input_dir, "generated.fsh")
        with open(fsh_path, "w") as f:
            f.write(fsh_content)
            
        # Run SUSHI (using npm.cmd or sushi.cmd depending on platform)
        # Usually 'sushi' is available in path if installed globally
        sushi_cmd = "sushi.cmd" if os.name == "nt" else "sushi"
        
        # Run sushi in the temp dir
        result = subprocess.run([sushi_cmd, "."], cwd=temp_dir, capture_output=True, text=True)
        
        # Check if validation passed
        if result.returncode == 0:
            # Try to read generated JSON
            output_dir = os.path.join(temp_dir, "fsh-generated", "resources")
            generated_jsons = {}
            if os.path.exists(output_dir):
                for filename in os.listdir(output_dir):
                    if filename.endswith(".json"):
                        with open(os.path.join(output_dir, filename), "r") as f:
                            generated_jsons[filename] = json.load(f)
            return True, result.stdout, generated_jsons
        else:
            return False, result.stdout + "\\n" + result.stderr, None
            
    except Exception as e:
        return False, str(e), None
    finally:
        # Clean up temp dir
        shutil.rmtree(temp_dir, ignore_errors=True)

if generate_btn:
    if not api_key:
        st.error("Please enter your Gemini API Key in the sidebar.")
    elif not erpnext_json.strip():
        st.error("Please enter ERPNext JSON.")
    else:
        with st.spinner("Generating FSH using Gemini..."):
            fsh_output = generate_fsh(api_key, model_name, erpnext_json)
            
        if fsh_output:
            st.session_state['fsh_output'] = fsh_output
            
            with st.spinner("Validating with SUSHI..."):
                success, logs, generated_jsons = validate_with_sushi(fsh_output)
                
            with output_placeholder.container():
                st.markdown("### Generated FSH")
                st.code(fsh_output, language="text")
                
                if success:
                    st.success("✅ SUSHI Validation Passed!")
                    st.markdown("### Compiled FHIR JSON")
                    if generated_jsons:
                        for filename, json_content in generated_jsons.items():
                            with st.expander(f"📄 {filename}"):
                                st.json(json_content)
                    else:
                        st.info("SUSHI passed, but no resources were generated (check your FSH instances).")
                else:
                    st.error("❌ SUSHI Validation Failed")
                    st.markdown("### SUSHI Logs")
                    st.code(logs, language="text")
