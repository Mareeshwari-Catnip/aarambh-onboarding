*** Settings ***
Documentation     Aarambh task-assignment bot (RPA) for use case 1.
...               Gives a new joiner the onboarding tasks that match their PROJECT:
...               all Mandatory tasks plus the tasks tagged with the joiner's project in Odoo.
...               Run by hand:  robot --variable CANDIDATE_ID:5 --variable HR_ID:1 --variable RESULT_FILE:out.json rpa/task_assignment.robot
Library           AarambhTaskBot.py
Test Teardown     Save Task Failure    ${RESULT_FILE}    ${CANDIDATE_ID}    ${TEST STATUS}    ${TEST MESSAGE}    ${STARTED_BY}

*** Variables ***
${CANDIDATE_ID}       ${EMPTY}
${HR_ID}              0
${DUE_DATE}           ${EMPTY}
${STARTED_BY}         HR
${RESULT_FILE}        task_assignment_result.json

*** Test Cases ***
Assign Onboarding Tasks By Project
    ${joiner}=       Read Joiner And Project    ${CANDIDATE_ID}
    ${templates}=    Fetch Task Templates From Odoo
    ${selection}=    Select Tasks For Project    ${templates}    ${joiner}[project]
    ${outcome}=      Assign Tasks To Joiner    ${joiner}    ${selection}    ${HR_ID}    ${DUE_DATE}
    ${result}=       Store Task Result In Spreadsheet    ${joiner}    ${selection}    ${outcome}    ${STARTED_BY}
    Write Task Result File    ${RESULT_FILE}    ${result}
