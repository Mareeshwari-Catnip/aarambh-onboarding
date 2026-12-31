*** Settings ***
Documentation    Candidate validation. A failed CHECK is recorded in the PDF; a failed TEST means the automation broke.
Library    candidate_library.py
Library    pdf_report_library.py

*** Test Cases ***
Retrieve Candidate
    Get Candidate Details    ${CANDIDATE_ID}
Validate Mandatory Details
    Validate Mandatory Details
Validate Email And Phone Format
    Validate Email And Phone Format
Retrieve Extracted Document Details
    Get Extracted Document Details
Compare Fields And Find Mismatches And Missing Information
    Compare Candidate And Document Fields
Validate Document Verification Status
    Validate Document Status
Retrieve HR Decision
    Get HR Approval Status
Generate Candidate Validation PDF
    ${data}=    Get Report Data
    Generate PDF Validation Report    ${data}    ${PDF_PATH}    ${REPORT_ID}
