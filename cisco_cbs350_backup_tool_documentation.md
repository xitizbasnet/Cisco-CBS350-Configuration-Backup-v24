# Cisco CBS350 Configuration Backup Tool (v24)

A multi-threaded Python automation script that connects to Cisco CBS350 switches over SSH, backs up their **running** and **startup** configurations, cleans the terminal output, and generates a formatted Excel summary report directly on your Windows Desktop.

---

## What This Code Does

Managing backups across many switches manually is slow and error-prone. This script automates the entire process in one run:

- **Verifies Credentials First:** Tests your SSH username and password on a reachable switch before launching bulk backups, preventing account lockouts or wasted time from typos.
- **Backs Up Multiple Switches in Parallel:** Uses multi-threading (`ThreadPoolExecutor`) to connect to up to 10 switches simultaneously (`MAX_WORKERS = 10`).
- **Handles Cisco CBS350 Quirks:** Supports standard SSH password authentication as well as interactive login prompts (`User Name:` / `Password:`) and automatically pages through `--More--` prompts.
- **Cleans Configuration Files:** Strips out ANSI color codes, control characters, echoed commands, pagination text, and trailing CLI prompts so you get clean `.cfg` files.
- **Generates a Styled Excel Report:** Builds a blue-and-white formatted Excel summary (`.xlsx`) with exporter details, totals, per-switch status, filenames, and error remarks.
- **Auto-Opens Results:** Automatically opens both the backup folder and the Excel summary report in Windows when finished.

---

## How It Works (Step-by-Step)

1. **Initialization & Desktop Detection**
   - Enables ANSI color output in the Windows console (green for success, red for errors).
   - Uses Windows Shell APIs (`ctypes`) to reliably locate the active Desktop folder (including OneDrive-redirected Desktops).

2. **User Input & Credential Verification**
   - Prompts you for the **Report Exporter Full Name** (used in the Excel report metadata and filename).
   - Prompts for your **Cisco SSH Username** and **Password** (password input is hidden using `getpass`).
   - Runs `verify_credentials()`, attempting to log into switches from `SWITCH_IPS` until one succeeds. If authentication fails, it lets you re-enter your credentials. If a switch is unreachable, it skips to the next one.

3. **Workspace Creation**
   - Creates a timestamped root folder on your Desktop:
     `Cisco_Config_Backup_<Month_DD_YYYY_HH-MM-SS>`

4. **Parallel SSH Backup (`backup_switch`)**
   - Submits every IP in `SWITCH_IPS` to a `ThreadPoolExecutor` pool.
   - For each switch:
     1. Connects via Paramiko SSH on port `22` and opens an interactive `vt100` shell.
     2. Handles password or interactive login prompts until the switch prompt (`>` or `#`) is detected.
     3. Runs `show system` to extract the switch hostname (falls back to the CLI prompt or `SWITCH_<IP>` if not found).
     4. Creates a dedicated subfolder: `<HOSTNAME>_<IP>`.
     5. Runs `show running-config`, automatically pressing Space for pagination prompts, cleans the output, and saves it.
     6. Runs `show startup-config`, cleans the output, and saves it.
     7. Records success or failure details and safely closes the SSH session.

5. **Excel Summary Generation (`create_excel_summary`)**
   - Sorts all switch results by IP address numerically.
   - Creates an Excel workbook with gridlines hidden, styled headers, zebra-striped rows, outer borders, and color-coded status cells (`SUCCESS` vs. `FAILED`).

6. **Completion & Launch**
   - Prints a summary table in the terminal.
   - Calls `os.startfile()` to open the backup folder and Excel report automatically.

---

## Final Output You Will See

### 1. Terminal Output
While running, you will see live status logs:
- `[AUTH CHECK]` / `[AUTH OK]` during credential verification
- `[START]`, `[LOGIN SUCCESS]` (green), `[HOSTNAME]`, `[COMMAND]`, `[SAVED]`, and `[SUCCESS]` for each switch
- `[FAILED]` (red) with the exact error reason if a switch cannot be backed up
- A final summary showing total switches, successful backups, failed backups, and full paths to the folder and Excel report

### 2. Desktop Folder Structure
A timestamped folder will appear on your Desktop containing one subfolder per switch and the Excel report:

```text
Desktop/
└── Cisco_Config_Backup_December_17_2026_09-10-25/
    ├── Cisco_Backup_Summary_December_17_2026_09-10-45_By_John_Doe.xlsx
    ├── SW-CORE-01_172.16.17.2/
    │   ├── SW-CORE-01_172.16.17.2_running_Config.cfg
    │   └── SW-CORE-01_172.16.17.2_startup-config.cfg
    ├── SW-ACCESS-02_172.16.17.3/
    │   ├── SW-ACCESS-02_172.16.17.3_running_Config.cfg
    │   └── SW-ACCESS-02_172.16.17.3_startup-config.cfg
    └── ...
```

### 3. Configuration Files (`.cfg`)
Each switch subfolder contains two cleaned, ready-to-archive text files:
- **`<HOSTNAME>_<IP>_running_Config.cfg`** — Output of `show running-config`
- **`<HOSTNAME>_<IP>_startup-config.cfg`** — Output of `show startup-config`

### 4. Excel Summary Report (`.xlsx`)
Named `Cisco_Backup_Summary_<Month_DD_YYYY_HH-MM-SS>_By_<Exporter_Name>.xlsx`, the workbook contains:
- **Title Banner:** Matches the report filename.
- **Metadata Block:**
  - Report Exporter Full Name
  - Backup Date & Time
  - Total Switches
  - Successful Backups
  - Failed Backups
- **Results Table** (sorted by IP address):
  - `S.N.`
  - `Switch Hostname`
  - `IP Address`
  - `Status` (`SUCCESS` or `FAILED`, highlighted in light red if failed)
  - `Running Config File`
  - `Startup Config File`
  - `Remarks / Error Details`

---

## Requirements

- **OS:** Windows (uses `ctypes` Windows APIs and `os.startfile`)
- **Python:** Python 3.8+
- **Libraries:** `paramiko`, `openpyxl`

Install dependencies with:

```bash
pip install paramiko openpyxl
```

---

## Configuration

Edit the settings near the top of `cisco_config_backup_v24.py` before running:

```python
SWITCH_IPS = [
    "192.0.2.10",
    "192.0.2.11",
    # Add your switch IPs here
]

MAX_WORKERS = 10          # Number of simultaneous SSH connections
SSH_PORT = 22             # SSH port
CONNECTION_TIMEOUT = 15   # Seconds to wait for SSH connection
COMMAND_TIMEOUT = 15      # Command timeout setting
```

---

## Usage

```bash
python cisco_config_backup_v24.py
```

1. Enter your **Full Name**.
2. Enter your **Cisco SSH Username** and **Password**.
3. Wait for all switches to complete; the backup folder and Excel report will open automatically.

---

## Notes Before Publishing to GitHub

- **Sanitize IP Addresses:** Replace any real internal IPs in `SWITCH_IPS` with placeholder addresses (e.g., `192.0.2.x`) before pushing publicly.
- **Ignore Backup Outputs:** Add `*.cfg`, `*.xlsx`, `__pycache__/`, and local backup folders to your `.gitignore` so sensitive switch configs are never committed.
- **Platform Note:** Running on Linux or macOS requires replacing the Windows-specific `ctypes` Desktop/ANSI calls and `os.startfile()`.

## License

Add your preferred license here (e.g., MIT License).