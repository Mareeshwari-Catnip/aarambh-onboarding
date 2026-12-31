*** Settings ***
Documentation     Aarambh intake bot (RPA).
...               Step 2: read new employee details from Excel/CSV.
...               Step 3: validate mandatory information and check duplicate employee records.
...               Then: e-mail each candidate and store the results in a spreadsheet.
...               One candidate:  robot --variable CANDIDATE_ID:5 --outputdir data/rpa/5 rpa/onboarding_intake.robot
...               Everyone:       robot --outputdir data/rpa/all rpa/onboarding_intake.robot
Library           AarambhRpa.py
Test Teardown     Save Failure If Needed    ${RESULT_FILE}    ${CANDIDATE_ID}    ${TEST STATUS}    ${TEST MESSAGE}

*** Variables ***
${CANDIDATE_ID}       ${EMPTY}
${SOURCE_FILE}        ${EMPTY}
${RESULT_FILE}        ${EMPTY}
${CHECK_ODOO}         yes
${SEND_MAIL}          yes

*** Test Cases ***
Step 2 - Read New Employee Details From Excel Or CSV
    ${source}=      Set Variable If    '${SOURCE_FILE}' == ''    ${NONE}    ${SOURCE_FILE}
    ${rows}=        Read All Candidate Rows    ${source}
    ${targets}=     Select Target Rows    ${rows}    ${CANDIDATE_ID}
    Set Suite Variable    ${ROWS}       ${rows}
    Set Suite Variable    ${TARGETS}    ${targets}
    ${count}=       Get Length    ${targets}
    Log    ${count} candidate(s) picked up from the file.

Step 3 - Validate Mandatory Information And Check Duplicate Records
    ${results}=     Validate Candidates    ${ROWS}    ${TARGETS}    ${CHECK_ODOO}
    Set Suite Variable    ${RESULTS}    ${results}
    Write Verdict File    ${RESULT_FILE}    ${results}    ${SOURCE_FILE}

Step 4 - Email Each Candidate
    Email Candidates    ${RESULTS}    ${SEND_MAIL}
    Write Verdict File    ${RESULT_FILE}    ${RESULTS}    ${SOURCE_FILE}

Step 5 - Store Results In Spreadsheet
    ${sheet}=       Store Results In Spreadsheet    ${RESULTS}
    Log    Results workbook: ${sheet}
