import paramiko
import time
import getpass
import re
import os
import ctypes
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
except ImportError:
    print("Missing required library 'openpyxl'. Install it using: pip install openpyxl")
    input("Press ENTER to exit...")
    raise


# ============================================================
# CISCO CBS350 CONFIGURATION BACKUP (v24)
# ============================================================

SWITCH_IPS = [
    "192.168.1.2",
    "192.168.1.3",
    "192.168.1.4",
    "192.168.1.5",
    "192.168.1.6",
    # "192.168.1.7",
    "192.168.1.8",
    "192.168.1.9",
    "192.168.1.10",
    "192.168.1.11",
    "192.168.1.12",
    "192.168.1.13",
    "192.168.1.14",
    "192.168.1.15",
    "192.168.1.16",
    "192.168.1.17",
    "192.168.1.19",
    "192.168.1.20",
    "192.168.1.21",
]

MAX_WORKERS = 10
SSH_PORT = 22
CONNECTION_TIMEOUT = 15
COMMAND_TIMEOUT = 15

PROMPT_REGEX = re.compile(
    r"[A-Za-z0-9_.:/()\-]+[>#]\s*$",
    re.MULTILINE
)


# ============================================================
# TERMINAL COLORS (GREEN = LOGIN SUCCESS, RED = ERROR)
# ============================================================

GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"


def enable_ansi_colors():
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING)
    except Exception:
        pass


def log_success(message):
    print(f"{GREEN}{message}{RESET}")


def log_error(message):
    print(f"{RED}{message}{RESET}")


# ============================================================
# WINDOWS DESKTOP DETECTION
# ============================================================

def get_desktop():
    try:
        CSIDL_DESKTOPDIRECTORY = 0x0010
        SHGFP_TYPE_CURRENT = 0
        buffer = ctypes.create_unicode_buffer(260)

        result = ctypes.windll.shell32.SHGetFolderPathW(
            None,
            CSIDL_DESKTOPDIRECTORY,
            None,
            SHGFP_TYPE_CURRENT,
            buffer
        )

        if result == 0 and buffer.value:
            desktop = Path(buffer.value)
            desktop.mkdir(parents=True, exist_ok=True)
            return desktop
    except Exception:
        pass

    home = Path.home()
    possible_locations = [
        home / "Desktop",
        home / "OneDrive" / "Desktop",
    ]

    for desktop in possible_locations:
        if desktop.exists():
            return desktop

    desktop = home / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    return desktop


# ============================================================
# TEXT & OUTPUT CLEANING
# ============================================================

def clean_text(value):
    if value is None:
        return ""

    value = str(value)
    value = re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", value)
    value = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", value)
    value = value.replace("--More--", "").replace("-- More --", "")
    return value.strip()


# ============================================================
# SSH CHANNEL HELPERS
# ============================================================

def read_channel(channel, timeout=5):
    output = ""
    start_time = time.time()
    last_data_time = time.time()

    while time.time() - start_time < timeout:
        received = False

        while channel.recv_ready():
            data = channel.recv(65535)
            if not data:
                break
            text = data.decode("utf-8", errors="ignore")
            output += text
            received = True
            last_data_time = time.time()

        if received:
            start_time = time.time()
        else:
            if time.time() - last_data_time > 1:
                break
            time.sleep(0.1)

    return output


def send_command(channel, command, wait_time=1.5):
    channel.send(command + "\n")
    time.sleep(wait_time)

    output = ""
    last_data_time = time.time()

    while True:
        received = False

        while channel.recv_ready():
            data = channel.recv(65535)
            if not data:
                break
            text = data.decode("utf-8", errors="ignore")
            output += text
            received = True
            last_data_time = time.time()

        lower_output = output.lower()

        pagination = (
            "more:" in lower_output
            or "--more--" in lower_output
            or "-- more --" in lower_output
            or "<space>, quit:" in lower_output
            or "one line: <return>" in lower_output
        )

        if pagination:
            output = re.sub(
                r"more:\s*<space>,\s*quit:.*",
                "",
                output,
                flags=re.IGNORECASE
            )
            output = re.sub(r"--more--", "", output, flags=re.IGNORECASE)
            output = re.sub(r"--\s*more\s*--", "", output, flags=re.IGNORECASE)
            channel.send(" ")
            time.sleep(0.7)
            continue

        if PROMPT_REGEX.search(output):
            time.sleep(0.3)
            if channel.recv_ready():
                continue
            break

        if not received and (time.time() - last_data_time > 3):
            break

        time.sleep(0.1)

    return output


# ============================================================
# UNIFIED CISCO SSH LOGIN (HANDLES PASSWORD + CBS350 INTERACTIVE)
# ============================================================

def connect_and_login(ip, username, password):
    transport = paramiko.Transport((ip, SSH_PORT))
    transport.start_client(timeout=CONNECTION_TIMEOUT)

    try:
        try:
            transport.auth_password(username, password)
        except paramiko.AuthenticationException as auth_err:
            if "allowed types" not in str(auth_err).lower():
                raise PermissionError("Authentication failed: invalid username or password.")
            transport.auth_none(username)

        channel = transport.open_session()
        channel.get_pty(term="vt100", width=200, height=50)
        channel.invoke_shell()

        output = read_channel(channel, 8)

        if not PROMPT_REGEX.search(output):
            lower_out = output.lower()
            if "user name:" in lower_out or "username:" in lower_out:
                channel.send(username + "\n")
                output += read_channel(channel, 8)

            if "password:" in output.lower() and not PROMPT_REGEX.search(output):
                channel.send(password + "\n")
                output += read_channel(channel, 8)

        if not PROMPT_REGEX.search(output):
            channel.send("\n")
            output += read_channel(channel, 5)

        lower_final = output.lower()
        if any(
            err in lower_final
            for err in [
                "authentication failed",
                "invalid user",
                "wrong password",
                "access denied",
                "login incorrect",
                "user name:",
                "password:",
            ]
        ) and not PROMPT_REGEX.search(output):
            raise PermissionError("Authentication failed: invalid username or password.")

        if not PROMPT_REGEX.search(output):
            raise Exception("Cisco switch prompt not detected")

        return transport, channel

    except Exception:
        try:
            transport.close()
        except Exception:
            pass
        raise


# ============================================================
# CREDENTIAL VERIFICATION BEFORE BACKUP
# ============================================================

def verify_credentials(username, password):
    for ip in SWITCH_IPS:
        transport = None
        channel = None
        try:
            print(f"[AUTH CHECK] Verifying credentials using {ip}...")
            transport, channel = connect_and_login(ip, username, password)
            log_success("[AUTH OK] Credentials verified successfully.\n")
            return True
        except PermissionError:
            return False
        except Exception as err:
            log_error(f"[AUTH CHECK] Skipping {ip} ({clean_text(str(err))}), trying next switch...")
            continue
        finally:
            if channel:
                try:
                    channel.close()
                except Exception:
                    pass
            if transport:
                try:
                    transport.close()
                except Exception:
                    pass

    raise Exception("Could not reach any switch to verify credentials. Check network connectivity.")


# ============================================================
# HOSTNAME & CONFIG CLEANUP
# ============================================================

def extract_hostname(system_output, ip):
    for raw_line in system_output.splitlines():
        line = clean_text(raw_line)
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key in ("system name", "hostname", "host name") and value:
            return value

    match = re.search(r"([A-Za-z0-9_.\-]+)[>#]", system_output)
    if match:
        return match.group(1)

    return f"SWITCH_{ip.replace('.', '_')}"


def sanitize_filename(name):
    name = clean_text(name)
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.rstrip(". ")
    return name if name else "Cisco_Switch"


def format_exporter_for_filename(exporter_name):
    cleaned = clean_text(exporter_name)
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("_.")
    return cleaned if cleaned else "Exporter"


def clean_config_output(output, command):
    lines = output.splitlines()
    cleaned = []

    for line in lines:
        clean_line = clean_text(line)
        if not cleaned and not clean_line:
            continue
        if clean_line.lower() == command.lower():
            continue

        lower = clean_line.lower()
        if lower.startswith("more:") or lower in ("--more--", "-- more --"):
            continue

        cleaned.append(line.rstrip())

    while cleaned:
        last = clean_text(cleaned[-1])
        if PROMPT_REGEX.search(last):
            cleaned.pop()
        else:
            break

    return "\n".join(cleaned).strip() + "\n"


# ============================================================
# BACKUP ONE SWITCH
# ============================================================

def backup_switch(ip, username, password, backup_root):
    transport = None
    channel = None

    result = {
        "success": False,
        "ip": ip,
        "hostname": "",
        "folder": "",
        "running_file": "",
        "startup_file": "",
        "error": "",
    }

    try:
        print(f"[START] Connecting to {ip}")
        transport, channel = connect_and_login(ip, username, password)
        log_success(f"[LOGIN SUCCESS] {ip}")

        print(f"[COMMAND] {ip} -> show system")
        system_output = send_command(channel, "show system", 2)
        hostname = extract_hostname(system_output, ip)
        print(f"[HOSTNAME] {ip} -> {hostname}")

        safe_hostname = sanitize_filename(hostname)
        folder_name = f"{safe_hostname}_{ip}"
        switch_folder = backup_root / folder_name
        switch_folder.mkdir(parents=True, exist_ok=True)

        # Running configuration: <HOSTNAME>_<IP>_running_Config.cfg
        print(f"[COMMAND] {ip} -> show running-config")
        running_output = send_command(channel, "show running-config", 3)
        running_config = clean_config_output(running_output, "show running-config")
        running_filename = f"{folder_name}_running_Config.cfg"
        running_file = switch_folder / running_filename
        running_file.write_text(running_config, encoding="utf-8", errors="ignore")
        print(f"[SAVED] {running_file}")

        # Startup configuration: <HOSTNAME>_<IP>_startup-config.cfg
        print(f"[COMMAND] {ip} -> show startup-config")
        startup_output = send_command(channel, "show startup-config", 3)
        startup_config = clean_config_output(startup_output, "show startup-config")
        startup_filename = f"{folder_name}_startup-config.cfg"
        startup_file = switch_folder / startup_filename
        startup_file.write_text(startup_config, encoding="utf-8", errors="ignore")
        print(f"[SAVED] {startup_file}")

        result["success"] = True
        result["hostname"] = hostname
        result["folder"] = str(switch_folder)
        result["running_file"] = str(running_file)
        result["startup_file"] = str(startup_file)

        print(
            f"\n[SUCCESS] {hostname} ({ip})\n"
            f"          Running : {running_filename}\n"
            f"          Startup : {startup_filename}\n"
        )

    except Exception as error:
        result["error"] = clean_text(str(error))
        log_error(f"\n[FAILED] {ip}\n         {error}\n")

    finally:
        if channel:
            try:
                channel.close()
            except Exception:
                pass
        if transport:
            try:
                transport.close()
            except Exception:
                pass

    return result


# ============================================================
# CREATE EXCEL BACKUP SUMMARY (BLUE & WHITE, NO GRIDLINES)
# ============================================================

def create_excel_summary(results, backup_root, exporter_name):
    export_now = datetime.now()
    file_timestamp = export_now.strftime("%B_%d_%Y_%H-%M-%S")
    report_timestamp = export_now.strftime("%B %d, %Y %H:%M:%S")
    exporter_slug = format_exporter_for_filename(exporter_name)

    # Excel file name: Cisco_Backup_Summary_December_16_2026_10-51-37_By_Xitiz_Basnet.xlsx
    report_base_name = f"Cisco_Backup_Summary_{file_timestamp}_By_{exporter_slug}"
    summary_file = backup_root / f"{report_base_name}.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active

    # Excel sheet tab limit is 31 chars
    tab_timestamp = export_now.strftime("%b_%d_%Y_%H-%M-%S")
    ws.title = f"Cisco_Backup_{tab_timestamp}"[:31]

    ws.views.sheetView[0].showGridLines = False

    PRIMARY_BLUE = "1F4E78"
    ACCENT_BLUE = "2F75B5"
    ZEBRA_BLUE = "EDF4FA"
    WHITE = "FFFFFF"
    BORDER_BLUE = "2F75B5"
    STATUS_FAIL_BG = "FCE4D6"
    STATUS_FAIL_TXT = "C00000"
    STATUS_OK_TXT = "1F4E78"

    thin_blue = Side(border_style="thin", color=BORDER_BLUE)
    medium_blue = Side(border_style="medium", color=PRIMARY_BLUE)

    cell_border = Border(
        left=thin_blue,
        right=thin_blue,
        top=thin_blue,
        bottom=thin_blue,
    )

    title_font = Font(name="Calibri", size=14, bold=True, color=WHITE)
    header_font = Font(name="Calibri", size=11, bold=True, color=WHITE)
    label_font = Font(name="Calibri", size=11, bold=True, color=PRIMARY_BLUE)
    regular_font = Font(name="Calibri", size=10, bold=False, color="1A1A1A")
    ok_font = Font(name="Calibri", size=10, bold=True, color=STATUS_OK_TXT)
    fail_font = Font(name="Calibri", size=10, bold=True, color=STATUS_FAIL_TXT)

    title_fill = PatternFill(start_color=PRIMARY_BLUE, end_color=PRIMARY_BLUE, fill_type="solid")
    header_fill = PatternFill(start_color=ACCENT_BLUE, end_color=ACCENT_BLUE, fill_type="solid")
    zebra_fill = PatternFill(start_color=ZEBRA_BLUE, end_color=ZEBRA_BLUE, fill_type="solid")
    white_fill = PatternFill(start_color=WHITE, end_color=WHITE, fill_type="solid")
    fail_fill = PatternFill(start_color=STATUS_FAIL_BG, end_color=STATUS_FAIL_BG, fill_type="solid")

    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]

    sorted_results = sorted(
        results,
        key=lambda r: tuple(int(part) for part in r["ip"].split("."))
    )

    ws.merge_cells("B2:H2")
    ws["B2"] = report_base_name
    ws["B2"].font = title_font
    ws["B2"].fill = title_fill
    ws["B2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 30
    for col_idx in range(2, 9):
        ws.cell(row=2, column=col_idx).border = cell_border

    metadata_rows = [
        ("Report Exporter Full Name", exporter_name),
        ("Backup Date & Time", report_timestamp),
        ("Total Switches", len(results)),
        ("Successful Backups", len(successful)),
        ("Failed Backups", len(failed)),
    ]

    for offset, (label, val) in enumerate(metadata_rows):
        row_num = 4 + offset
        ws.row_dimensions[row_num].height = 22

        lbl_cell = ws.cell(row=row_num, column=2, value=label)
        lbl_cell.font = label_font
        lbl_cell.fill = zebra_fill
        lbl_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        lbl_cell.border = cell_border

        ws.merge_cells(start_row=row_num, start_column=3, end_row=row_num, end_column=5)
        val_cell = ws.cell(row=row_num, column=3, value=val)
        val_cell.font = regular_font
        val_cell.fill = white_fill
        val_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        for c in range(3, 6):
            ws.cell(row=row_num, column=c).border = cell_border
            ws.cell(row=row_num, column=c).fill = white_fill

    table_start_row = 10
    headers = [
        "S.N.",
        "Switch Hostname",
        "IP Address",
        "Status",
        "Running Config File",
        "Startup Config File",
        "Remarks / Error Details",
    ]

    ws.row_dimensions[table_start_row].height = 25
    for idx, heading in enumerate(headers, start=2):
        cell = ws.cell(row=table_start_row, column=idx, value=heading)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border

    for sn, item in enumerate(sorted_results, start=1):
        row_num = table_start_row + sn
        ws.row_dimensions[row_num].height = 22

        is_ok = item["success"]
        row_fill = white_fill if sn % 2 == 1 else zebra_fill

        row_values = [
            sn,
            item["hostname"] if item["hostname"] else "N/A",
            item["ip"],
            "SUCCESS" if is_ok else "FAILED",
            Path(item["running_file"]).name if item["running_file"] else "-",
            Path(item["startup_file"]).name if item["startup_file"] else "-",
            "Backup completed successfully" if is_ok else item["error"],
        ]

        for col_offset, value in enumerate(row_values):
            col_idx = 2 + col_offset
            cell = ws.cell(row=row_num, column=col_idx, value=value)
            cell.border = cell_border

            if col_offset == 0:
                cell.font = regular_font
                cell.fill = row_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif col_offset == 3:
                cell.font = ok_font if is_ok else fail_font
                cell.fill = row_fill if is_ok else fail_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.font = fail_font if (not is_ok and col_offset == 6) else regular_font
                cell.fill = row_fill
                cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)

    def apply_outer_border(min_col, min_row, max_col, max_row):
        for r in range(min_row, max_row + 1):
            for c in range(min_col, max_col + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = Border(
                    top=medium_blue if r == min_row else cell.border.top,
                    bottom=medium_blue if r == max_row else cell.border.bottom,
                    left=medium_blue if c == min_col else cell.border.left,
                    right=medium_blue if c == max_col else cell.border.right,
                )

    apply_outer_border(2, 2, 8, 2)
    apply_outer_border(2, 4, 5, 8)
    apply_outer_border(2, table_start_row, 8, table_start_row + len(sorted_results))

    column_widths = {
        "A": 3,
        "B": 28,
        "C": 22,
        "D": 18,
        "E": 14,
        "F": 44,
        "G": 46,
        "H": 45,
    }
    for col_letter, width in column_widths.items():
        ws.column_dimensions[col_letter].width = width

    wb.save(summary_file)
    return summary_file


# ============================================================
# MAIN
# ============================================================

def main():
    enable_ansi_colors()

    print()
    print("=" * 70)
    print("       CISCO CBS350 CONFIGURATION BACKUP")
    print("=" * 70)
    print()

    desktop = get_desktop()
    print(f"Switches configured : {len(SWITCH_IPS)}")
    print(f"Parallel connections: {MAX_WORKERS}")
    print(f"Desktop location    : {desktop}")
    print()

    while True:
        exporter_name = input("Enter Report Exporter Full Name: ").strip()
        if exporter_name:
            break
        log_error("Report Exporter Full Name cannot be empty. Please try again.\n")

    print()

    while True:
        username = input("Enter Cisco Username: ").strip()
        if not username:
            log_error("Username cannot be empty. Please enter your credentials again.\n")
            continue

        password = getpass.getpass("Enter Cisco Password: ")
        if not password:
            log_error("Password cannot be empty. Please enter your credentials again.\n")
            continue

        print()
        if verify_credentials(username, password):
            break
        else:
            log_error("\n[ERROR] You have entered wrong credentials. Please re-enter your credentials.\n")

    now = datetime.now()
    folder_timestamp = now.strftime("%B_%d_%Y_%H-%M-%S")

    backup_root = desktop / f"Cisco_Config_Backup_{folder_timestamp}"
    backup_root.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print("STARTING CONFIGURATION BACKUP")
    print(f"Backup Folder: {backup_root}")
    print("=" * 70)
    print()

    results = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(backup_switch, ip, username, password, backup_root): ip
            for ip in SWITCH_IPS
        }

        for future in as_completed(futures):
            ip = futures[future]
            try:
                results.append(future.result())
            except Exception as error:
                results.append({
                    "success": False,
                    "ip": ip,
                    "hostname": "",
                    "folder": "",
                    "running_file": "",
                    "startup_file": "",
                    "error": clean_text(str(error)),
                })

    summary_file = create_excel_summary(
        results=results,
        backup_root=backup_root,
        exporter_name=exporter_name,
    )

    successful = sum(1 for r in results if r["success"])
    failed = sum(1 for r in results if not r["success"])

    print()
    print("=" * 70)
    print("             BACKUP COMPLETED")
    print("=" * 70)
    print()
    print(f"Report Exporter: {exporter_name}")
    print(f"Total switches : {len(results)}")
    print(f"Successful     : {successful}")
    print(f"Failed         : {failed}")
    print()
    print("Backup location:")
    print(backup_root)
    print()
    print("Excel Summary:")
    print(summary_file)
    print()

    print("Opening backup folder...")
    try:
        os.startfile(str(backup_root))
        print("[OK] Backup folder opened.")
    except Exception as error:
        log_error("[WARNING] Could not open backup folder.")
        log_error(str(error))

    print("Opening Excel summary report...")
    try:
        os.startfile(str(summary_file))
        print("[OK] Excel summary opened.")
    except Exception as error:
        log_error("[WARNING] Could not open Excel summary report.")
        log_error(str(error))

    print()
    print("=" * 70)
    print("SCAN FINISHED")
    print("=" * 70)
    print()
    input("Press ENTER to close this window...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log_error("\nProgram cancelled by user.")
        input("Press ENTER to close...")
    except Exception as error:
        print()
        print("=" * 70)
        log_error("PROGRAM ERROR")
        print("=" * 70)
        print()
        log_error(str(error))
        print()
        input("Press ENTER to close...")