# Field app sample files

Small files for trying **Import/Export, Import, Daily logs and time sheets from another app** (`field_import.py`), and for its tests.

**These are modelled, not real exports.** Nobody exported them from the apps. Each uses the column names the app's own help pages or blog publish (sources in `docs/setup-integrations.md`), with made-up people, jobs and hours. How a real export writes dates, times and blanks may differ: check the first real file from each app against the preview.

| File | Modelled on |
|---|---|
| `raken-time-cards.csv` | Raken, Time card by worker: every published column, in the published order |
| `clockshark-csv-export.csv` | ClockShark, CSV Export: every published column, in the published order |
| `heavyjob-employee-detail.csv` | HeavyJob, Employee Detail report ("Payroll Verification" template): its published column names; that it saves to CSV with them is inferred |
| `heavyjob-cost-code-detail.csv` | HeavyJob, Cost Code Detail report ("Labor and Equipment Cost by Day" template), without the cost columns; the same |
| `jobber-visits.csv` | Jobber, Visits report: part of its published columns, as Selected Columns gives |
| `other-app-daily-log.csv` | No app: columns for the mapping screen |

The jobs named: Oak Street Kitchen (12 Oak St) and Mill Creek Clubhouse (400 Mill Creek Rd).
