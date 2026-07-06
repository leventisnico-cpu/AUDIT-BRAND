# AUDIT-BRAND
Help freight companies recover cash

## fmcsa-prospector

`fmcsa_prospector.py` builds a prospect list of **active, for-hire motor
carriers with 20–150 power units headquartered in the continental US**
(AK, HI, PR, and non-US addresses excluded) from the public FMCSA MCMIS
carrier census, deduped by USDOT number.

Requires Python 3.8+ — standard library only, nothing to install.

### Outputs

| File | Contents |
|---|---|
| `prospects.csv` | legal name, DBA name, DOT#, power units, drivers, street, city, state, zip, officer name, phone — sorted by power units, descending |
| `email_finder_upload.csv` | officer full name, company name, best-guess website (derived from the carrier's email domain when it isn't a free-mail provider; blank otherwise) — ready to upload to Hunter/Apollo/etc. |

A summary (total carriers + top-10 state breakdown) prints when the run
finishes.

### Monthly data refresh

Run this once a month to rebuild the list from the latest census data:

```bash
python3 fmcsa_prospector.py
```

Or as a cron job (1st of each month, 6am):

```cron
0 6 1 * * cd /path/to/AUDIT-BRAND && python3 fmcsa_prospector.py >> prospector.log 2>&1
```

The script pulls the FMCSA **Motor Carrier Census Information** dataset
from data.transportation.gov (Socrata dataset `az4n-8mr2`, refreshed
monthly by FMCSA) with server-side filters, so it only downloads the rows
it needs instead of the full ~1 GB file.

### Flags

```
--state XX          only carriers headquartered in one state (e.g. --state TX)
--min-trucks N      minimum power units (default 20)
--max-trucks N      maximum power units (default 150)
--file PATH         use a local census CSV instead of downloading
--output PATH       prospects output path (default prospects.csv)
--email-finder-output PATH
                    email-finder output path (default email_finder_upload.csv)
```

### If the download fails

If the download URL has changed or your network blocks it, the script
prints instructions and exits. Get the census file manually from one of:

1. **data.transportation.gov** (no login):
   <https://data.transportation.gov/Trucking-and-Motorcoaches/Motor-Carrier-Census-Information/az4n-8mr2>
   → Export → CSV
2. **FMCSA SAFER Company Census File**:
   <https://ai.fmcsa.dot.gov/SMS/Tools/Downloads.aspx>
3. **FMCSA Data Dissemination Program** (full MCMIS extract — the only
   variant that includes company officer names):
   <https://ask.fmcsa.dot.gov> → search "MCMIS census file"

Then run:

```bash
python3 fmcsa_prospector.py --file /path/to/census.csv
```

All three layouts are recognized (column names are matched case-insensitively
against known aliases). If the file lacks carrier-status or for-hire-authority
columns, the script says so and skips those filters rather than guessing.

### Smoke test

`sample_data/sample_census.csv` is a small **synthetic** census file (all
names/DOT numbers are fake) covering the edge cases — duplicates, AK/HI/PR,
foreign, private fleets, inactive carriers, out-of-range fleet sizes:

```bash
python3 fmcsa_prospector.py --file sample_data/sample_census.csv
```
