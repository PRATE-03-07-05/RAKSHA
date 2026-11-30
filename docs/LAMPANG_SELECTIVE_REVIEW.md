# Lampang ESI in the Raksha demo

From the project root on Windows, with Docker Desktop running:

```powershell
.\scripts\start-raksha-lampang.ps1
```

Open `http://localhost:5173`, sign in as a field worker and open **Risk Assessment**.
Record the vitals and pain rating, injury status, and the six Lampang intake fields.
The app displays a **Lampang ESI research estimate** if the confidence cutoff is met.
Otherwise it displays **Clinician review**. The estimate or review status is saved
in the patient record. An offline assessment requests the estimate on sync.

The launcher starts the worker in `output/lampang_tabicl_env` on the Windows host
and gives the backend a private token to use it. The backend sends only the 14 model
inputs. If the worker is unavailable, the screen saves the rule assessment and shows
**Clinician review**. Docker Compose alone starts the app in that review mode.

## Local batch research

Run the Lampang ESI model with its validation-selected confidence cutoff of `0.8073755186270583`. A supported case at or above the cutoff returns `RESEARCH_ESTIMATE`. A case below the cutoff or outside the supported intake schema returns `CLINICIAN_REVIEW` with a null ESI level. The returned score is the model's highest class probability.

The benchmark replay scored 8,495 previously evaluated visits from one hospital. It returned 4,896 estimates, of which 4,672 matched the recorded ESI level. That is 95.42% exact accuracy at 57.63% coverage. The other 3,599 cases went to review. The accepted group included 44 urgent cases assigned a less urgent level. This local research output does not determine clinical priority or trigger referrals.

From the `backend` directory, run the existing local TabICL environment with a JSON intake file:

```powershell
$env:HF_HUB_OFFLINE = '1'
& ../output/lampang_tabicl_env/Scripts/python.exe -m ml.inference.lampang_selective --input intake.json --output decisions.json
```

Replace `--input intake.json` with `--evaluate` to reproduce the benchmark. The command uses the saved Lampang training context, pretrained checkpoint, and fitted models in the workspace. Use a fresh output filename on each run.

The input file is a JSON array with a unique `case_id` per record. This example shows the format:

```json
[
  {
    "case_id": "example-01",
    "age": 45,
    "spo2": 98,
    "respiratory_rate": 18,
    "temperature": 36.8,
    "heart_rate": 82,
    "systolic": 125,
    "diastolic": 78,
    "pain_score": 4,
    "gcs": 15,
    "sex": "female",
    "complaint_code": "1",
    "carrier": "self",
    "transport": "walk",
    "shift": "morning"
  }
]
```

Use years for age, percent for SpO₂, Celsius for temperature, mmHg for blood pressure, and readings per minute for pulse and respiratory rate. Use the original Lampang complaint and arrival categories from the research data. Both blood-pressure values can be explicitly null when absent. Unsupported values and unrecognized categories go to review. The cutoff applies to each case, so coverage can vary with the input population.
