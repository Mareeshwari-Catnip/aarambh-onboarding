# Aarambh – HR Employee Onboarding (Catnip InfoTech Private Limited)

Stage 1: new UI, candidate and HR login, candidate dashboard, HR dashboard, registration form.

## Folder layout
    aarambh-onboarding/
      backend/   main.py, auth_core.py, create_hr.py, requirements.txt
      frontend/  login.html, signup.html, dashboard.html, hr.html, register.html,
                 style.css, auth.js, dashboard.js, hr.js, app.js

## Run (Windows Command Prompt)
    cd aarambh-onboarding\backend
    pip install -r requirements.txt
    uvicorn main:app --reload --port 5500

Open http://localhost:5500

## Create an HR account (HR cannot sign up on the website)
In a second Command Prompt window:
    cd aarambh-onboarding\backend
    python create_hr.py
Then sign in on the HR tab of the login page.

## Who sees what
- Candidate: signs up on the website -> dashboard.html (journey, progress) -> register.html (form)
- HR: created with create_hr.py -> hr.html (KPIs, pipeline, candidate list)
- Each role is redirected away from the other role's pages.

## Notes
- Data is stored in backend\aarambh.db (SQLite). Do not commit this file to GitHub.
- An older aarambh.db is upgraded automatically (a status column is added).
- The HR dashboard can mix in clearly tagged SAMPLE candidates for previewing (toggle on the page).
- Registration form data is not saved yet. That is the next stage (backend endpoint + PostgreSQL).
AARAMBH - STEPS 6 AND 7: ONBOARDING CHECKLIST + HR/IT NOTIFICATION
===================================================================

1) COPY FILES  (into C:\Odoo19-Automation\aarambh-onboarding\)
   NEW      backend\onboarding_core.py, odoo_onboarding.py, notifier.py, onboarding_service.py
   CHANGED  backend\main.py            (includes all earlier updates)
            frontend\hr.js             (includes the earlier "View in Odoo" change)
            frontend\hr_approval.js    (includes the earlier fixes)
   Restart uvicorn, then press Ctrl+Shift+R on the HR page.

2) ODOO PREREQUISITES
   a) Install the Project app:  Apps > search "Project" > Install.
   b) Create Odoo users for the people who should receive tasks
      (Settings > Users). The login is usually their email.
   c) For the manager task: the reporting manager's employee record needs a
      linked user (Employees > open the manager > "Create User").
   Tasks whose assignee is not found are still created, tagged HR / IT /
   Reporting Manager, and shown as "unassigned" in the HR panel.

3) ADD TO backend\.env
   ONBOARDING_HR_LOGINS=hr.user@yourcompany.com
   ONBOARDING_IT_LOGINS=it.user@yourcompany.com
   # optional: email to the HR and IT teams (skipped and logged if not set)
   HR_NOTIFY_EMAIL=hr-team@yourcompany.com
   IT_NOTIFY_EMAIL=it-team@yourcompany.com
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USER=yourmailbox@gmail.com
   SMTP_PASSWORD=<app password, not your normal password>
   SMTP_FROM=yourmailbox@gmail.com
   # optional: ONBOARDING_PROJECT_NAME=Employee Onboarding

4) WHAT HAPPENS
   HR approves -> Odoo employee is created -> the "Employee Onboarding" project
   is found or created -> 7 tasks are created (3 HR, 3 IT, 1 reporting manager),
   due dates counted back from the joining date (never in the past) ->
   candidate status becomes "Onboarding in progress" -> HR and IT are emailed
   the list of their pending tasks.
   If the checklist step fails, the employee and approval stay as they are and
   the HR page shows the reason. In the candidate list, press "Onboarding tasks"
   on that row, then "Create onboarding checklist" to retry. Retrying never
   creates a task twice.

5) NEW API (HR only)
   GET  /api/hr/candidates/{id}/onboarding        checklist with live status from Odoo
   POST /api/hr/candidates/{id}/onboarding/start  create the checklist / missing tasks

6) EDIT THE CHECKLIST
   The task list is the CHECKLIST table at the top of backend\odoo_onboarding.py
   (key, team, title, days from joining date, description).
   Keep each key unchanged once candidates use it.
AARAMBH - STEP 8: ONBOARDING COMPLETION REPORT
==============================================
COPY into C:\Odoo19-Automation\aarambh-onboarding\
  NEW      backend\onboarding_report.py
  CHANGED  backend\main.py, onboarding_core.py, onboarding_service.py, frontend\hr_approval.js
Restart uvicorn, then Ctrl+Shift+R on the HR page.

USE
  HR page > candidate row > "Onboarding tasks" > "Completion report"  (printable page; use
  "Print or save as PDF")  or  "All employees (CSV)"  (opens in Excel).
  API:  GET /api/hr/candidates/{id}/onboarding/report   GET /api/hr/reports/onboarding.csv

STATUS SYNC
  When every task is Done in Odoo, the candidate becomes "Completed" in the HR portal.
  If a task is reopened later, the candidate returns to "Onboarding in progress".
  This updates when HR opens the Onboarding tasks panel or a report.
  In Odoo, mark a task finished with the circle at the end of its row > Done.
AARAMBH - CREWAI REVIEW (workflow step 5)
=========================================
COPY into C:\Odoo19-Automation\aarambh-onboarding\
  NEW      backend\discrepancy_crew.py
  CHANGED  backend\document_validation.py, backend\requirements.txt, frontend\hr.js
Then:  pip install crewai     (needs Python 3.10 to 3.13)   and restart uvicorn, Ctrl+Shift+R on the HR page.
If CrewAI is not installed the app still works; the HR report just says the AI review is unavailable.

WHAT IT DOES
After documents are validated, three CrewAI agents review the comparison and write an advisory note for HR:
  1. Extraction Reviewer   - are the values read from each document plausible?
  2. Comparison Analyst    - why do candidate and document differ (initials, spelling, real conflict) and how serious?
  3. Discrepancy Reporter  - one short review: severity and a suggested action for every flagged item
The note appears at the top of the HR validation report ("AI review (CrewAI)").

RULES BUILT IN
- Advisory only: it never changes the comparison, approves or rejects anyone.
- It only sees the masked values already shown in the HR report, never the documents themselves.
- Text from documents is treated as untrusted data; the agents are told not to follow instructions inside it.
- If every field matched with good confidence, no model is called (no cost).
- Every flagged issue reaches HR even if the AI skips it; the AI cannot say "looks consistent" when something
  was flagged; invented fields are dropped.
- CrewAI usage telemetry is switched off. Uses the same AWS_REGION, BEDROCK_MODEL_ID and AWS keys as extraction.
- backend\.env:  CREWAI_REVIEW=off  turns it off.
- Cost: 3 model calls per validation that has something to review.