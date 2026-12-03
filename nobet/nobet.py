#!/usr/bin/env python3
"""On-duty check for the Claude account pool ("nobet").

The owner decided on 30 Nov 2026 that this duty belongs to a Team SAFe agent
and must not depend on the orchestrator's desktop session. The agent runs this
file in the foreground at the start of a run:

    python3 -I <metaops>/nobet/nobet.py

One run does five things and then exits:

  1. Reports the cap of the owner's account (pool name 01). It only reads the
     pool's 01.olcum and 01.dolu files. It never measures, closes or opens the
     account; the pool does that (design AJA-4267, section 2).
  2. Declines "Connect Anthropic" cards that a usage limit caused.
  3. Releases agents that Paperclip parked although the pool has a free account.
  4. Reports run records whose process is gone (dead runs, AJA-5024). It reads
     the Paperclip API with a time limit, writes a "DİKKAT" line per dead record
     and cancels nothing: the cancel call cannot verify the process is dead.
  5. Prints the state of the pool.

The file starts maintenance at most once in ten minutes. A sooner call reports
only the pool. Lines that start with "DİKKAT" tell the agent what to do next.
It creates no scheduled job and leaves no background process.

Environment: NOBET_DURUM_DIR (state, lock and log), CLAUDE_HAVUZ_DIR (pool
folder; its durum/ holds the markers), NOBET_SINIR (cap shown, default 0.58),
NOBET_HESAPLAR (accounts, default "01 02 03 04 05 06"), OLU_CALISMA_MIN_SANIYE
(minimum age of a dead record, default 180), OLU_CALISMA_SURE (time limit of
that step in seconds, default 120), PAPERCLIP_COMPANY_ID (the company scanned) and the variables of paperclip_baglanti.py.
"""
import fcntl
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paperclip_baglanti as pc  # noqa: E402

MIN_GAP = 600
DEFAULT_TOTAL_SECONDS = 450
POOL_SECONDS = 30
FINISH_SECONDS = 2
DEFAULT_HAVUZ = os.path.join("~", ".config", "claude-denetim", "paperclip", "claude-havuz")
LIVE_LIMIT = 50  # Paperclip returns at most this many live runs
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
MODELS = ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5")
say = pc.log


def load(name):
    spec = importlib.util.spec_from_file_location("nobet_" + name, os.path.join(HERE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def state_file():
    return os.path.join(pc.durum_dir(), "nobet-durum.json")


def read_state():
    try:
        with open(state_file(), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def write_state(state):
    path = state_file()
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(state, handle)
    os.replace(path + ".tmp", path)


def pool_state_dir():
    return os.path.join(os.path.expanduser(os.environ.get("CLAUDE_HAVUZ_DIR") or DEFAULT_HAVUZ), "durum")


def cap():
    return float(os.environ.get("NOBET_SINIR") or 0.58)


def accounts():
    return (os.environ.get("NOBET_HESAPLAR") or "01 02 03 04 05 06").split()


def marker(name):
    try:
        with open(os.path.join(pool_state_dir(), name), encoding="utf-8") as handle:
            return int(float(handle.read().strip()))
    except (OSError, ValueError):
        return 0


def read_measurement():
    """Return the pool's 01.olcum as a dict, None when missing; ValueError when broken.

    Expected form: {"oran": 0.42, "yenilenme": <epoch seconds>, "durum": "allowed"}.
    """
    path = os.path.join(pool_state_dir(), "01.olcum")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        raise ValueError(str(err))
    if not isinstance(data, dict) or not isinstance(data.get("oran"), (int, float)):
        raise ValueError("oran alanı yok")
    return data


def cap_step(state):
    now = time.time()
    closed = marker("01.dolu")
    if closed > now:
        say("Proje sahibinin hesabı (01) ajanlara kapalı. Açılış: %s."
            % time.strftime("%d.%m %H.%M", time.localtime(closed)))
        return
    try:
        data = read_measurement()
    except ValueError:
        say("DİKKAT: Proje sahibinin hesabının ölçüm dosyası okunamadı. Bu durumu nöbet işine yazın.")
        return
    if data is None:
        say("Proje sahibinin hesabı için ölçüm yok. Havuz henüz ölçüm yazmadı.")
        return
    used = float(data["oran"])
    say("Proje sahibinin hesabı: haftalık kota yüzde %d dolu. Sınır yüzde %d." % (round(used * 100), round(cap() * 100)))
    if used >= cap() or data.get("durum") == "rejected":
        say("DİKKAT: Hesap sınırda ama havuz kapatmamış. Bu durumu nöbet işine yazın. Hesabı siz açmayın ve kapatmayın.")


def cards_step(state):
    cards = load("baglanti_karti_reddet")
    if cards.main() != 0:
        say("DİKKAT: Kullanım sınırı dışında bir nedenle açılmış bağlantı kartı var. Kartı okuyun ve nöbet işine yazın.")


def release_step(state):
    busy = subprocess.run(["pgrep", "-f", "kota_beklemesi_ac.py"], capture_output=True).returncode == 0
    if busy:
        say("DİKKAT: Ajan açma adımı atlandı. Açma betiği zaten çalışıyor.")
        return
    if not pc.wait_for_load(tries=1):
        say("DİKKAT: Ajan açma adımı atlandı. Yük yüksek.")
        return
    opener = load("kota_beklemesi_ac")
    opener.main(tries=int(os.environ.get("KOTA_AC_DENEME") or 1),
                wait_seconds=int(os.environ.get("KOTA_AC_SURE") or 330))


def process_is_gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:  # the process exists but belongs to someone else
        return False
    return False


def report_dead_runs():
    """Read running records through the API and warn about dead ones. Writes nothing.

    Returns True when something was reported. Raises on an unreadable or
    unexpected answer; the caller turns that into one warning line.
    """
    # A process number only means something on the machine Paperclip runs on.
    if urlsplit(pc.api_base()).hostname not in LOCAL_HOSTS:
        raise RuntimeError("Paperclip başka bir makinede. Nöbet süreçleri denetleyemez.")
    runs_api = load("kota_beklemesi_ac")
    company = os.environ.get("PAPERCLIP_COMPANY_ID")
    if not runs_api.valid_id(company):
        raise RuntimeError("Paperclip şirket kimliği doğrulanamadı.")
    minimum_age = int(os.environ.get("OLU_CALISMA_MIN_SANIYE") or 180)
    deadline = time.monotonic() + int(os.environ.get("OLU_CALISMA_SURE") or 120)

    def read(path, expected):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        status, data = pc.get(path, timeout=min(left, 40))
        if status != 200 or not isinstance(data, expected):
            raise RuntimeError("Paperclip kaydı okunamadı (HTTP %s)." % status)
        return data

    def age(record):
        started = runs_api.parse_date(record.get("processStartedAt") or record.get("startedAt"))
        if started is None:
            raise RuntimeError("Çalışmanın başlangıç saati doğrulanamadı.")
        return (datetime.now(timezone.utc) - started).total_seconds()

    live = read("/companies/%s/live-runs" % company, list)
    reported = False
    seen = set()

    def live_rows():
        nonlocal reported
        yield from live
        if len(live) < LIVE_LIMIT:
            return
        agents = runs_api.company_agents(company, reader=read)
        if any(row.get("agentId") not in agents for row in live):
            reported = True
            say("DİKKAT: Nöbet listedeki bazı ajanları okuyamadı. Çalışma listesi eksik olabilir.")
        for agent, name in agents.items():
            history = runs_api.agent_runs(company, agent, reader=read)
            if len(history) >= runs_api.RUN_LIMIT:
                reported = True
                say(f"DİKKAT: {name} için liste eksik olabilir. Çalışma listesi doldu.")
            yield from ({**run, "agentName": name} for run in history if run["status"] == "running")

    for row in live_rows():
        if (not isinstance(row, dict) or row.get("companyId") != company
                or not runs_api.valid_id(row.get("id")) or not runs_api.valid_id(row.get("agentId"))
                or not isinstance(row.get("agentName"), str)):
            raise RuntimeError("Canlı çalışma kaydı doğrulanamadı.")
        if row["id"] in seen or row.get("status") != "running" or age(row) < minimum_age:
            continue
        seen.add(row["id"])
        run = read("/heartbeat-runs/%s" % row["id"], dict)
        if (run.get("id") != row["id"] or run.get("companyId") != company
                or run.get("agentId") != row.get("agentId")):
            raise RuntimeError("Çalışma kaydı liste ile eşleşmedi.")
        if run.get("status") != "running" or age(run) < minimum_age:
            continue  # it finished or restarted since the list was read
        pid = run.get("processPid")
        if type(pid) is not int or pid <= 0:
            reported = True
            say("DİKKAT: %s ajanının %s çalışmasında süreç numarası yok. Nöbet bu kaydı denetleyemedi. "
                "Bu durumu nöbet işine yazın." % (row["agentName"], row["id"]))
        elif process_is_gone(pid):
            reported = True
            say("DİKKAT: Ölü çalışma kaydı var: %s, çalışma %s. Süreç %d yok. Nöbet kaydı kapatmadı. "
                "Bu durumu nöbet işine yazın." % (row["agentName"], row["id"], pid))
    return reported


def dead_run_step(state):
    """Read run records and warn when a process is gone."""
    try:
        reported = report_dead_runs()
    except TimeoutError:
        say("DİKKAT: Ölü çalışma adımı atlandı. Süre sınırı doldu.")
        return
    except (OSError, ValueError, RuntimeError) as err:
        say("DİKKAT: Ölü çalışma adımı durdu. %s Bu durumu nöbet işine yazın." % str(err)[:160])
        return
    if not reported:
        say("Ölü çalışma kaydı yok.")


def pool_step(state):
    now = time.time()
    open_any = False
    for account in accounts():
        whole = marker(account + ".dolu")
        if whole > now:
            say("Hesap %s kapalı. Açılış: %s." % (account, time.strftime("%d.%m %H.%M", time.localtime(whole))))
            continue
        free = [m.replace("claude-", "") for m in MODELS if marker("%s-%s.dolu" % (account, m)) <= now]
        if free:
            open_any = True
        say("Hesap %s açık. Kullanılabilen modeller: %s." % (account, ", ".join(free) or "yok"))
    if not open_any:
        say("DİKKAT: Bütün Claude hesapları dolu. Proje sahibine bir soru kartı açın ve durumu bildirin.")


STEP_SETTINGS = {
    "cap_step": (cap_step, "Hesap sınırı", 10),
    "cards_step": (cards_step, "Kart", 90),
    "release_step": (release_step, "Ajan açma", 210),
    "dead_run_step": (dead_run_step, "Ölü çalışma", 120),
    "pool_step": (pool_step, "Hesap havuzu", POOL_SECONDS),
}
STEPS = tuple(step for step, _, _ in STEP_SETTINGS.values())


def total_seconds():
    raw = os.environ.get("NOBET_TOPLAM_SURE")
    if raw is None:
        return DEFAULT_TOTAL_SECONDS
    try:
        seconds = int(raw)
        if 10 <= seconds <= DEFAULT_TOTAL_SECONDS:
            return seconds
    except ValueError:
        pass
    say("DİKKAT: NOBET_TOPLAM_SURE 10 ile 450 arasında olmalı. Nöbet 450 saniye kullanacak.")
    return DEFAULT_TOTAL_SECONDS


def run_step(name, deadline):
    _, label, limit = STEP_SETTINGS[name]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        say(f"DİKKAT: {label} adımı atlandı. Toplam süre doldu.")
        return False
    say(f"{label} adımının bitmesi bekleniyor.")
    command = [sys.executable, "-I", "-u", "-X", "utf8",
               os.path.join(HERE, "nobet.py"), "--adim", name]
    child = None
    try:
        # Defer SIGTERM until we have a handle to the child we must clean up.
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        try:
            child = subprocess.Popen(command, start_new_session=True)
        except OSError:
            say(f"DİKKAT: {label} adımı atlandı. Süreç başlamadı.")
            return False
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        result = child.wait(timeout=max(0, min(limit, deadline - time.monotonic())))
    except BaseException as err:
        if child is not None and child.returncode is None:
            # Stop the step and any children before moving on.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
        if isinstance(err, subprocess.TimeoutExpired):
            say(f"DİKKAT: {label} adımı atlandı. Süre sınırı doldu.")
            return False
        raise

    if result != 0:
        say(f"DİKKAT: {label} adımı durdu. Süreç hata verdi.")
    return result == 0


def run_duty(argv, steps, deadline):
    with open(os.path.join(pc.durum_dir(), ".kilit"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("Başka bir nöbet koşusu sürüyor. Şimdi gerek yok.")
            return
        state = read_state()
        since = time.time() - state.get("son", 0)
        if since < MIN_GAP and "--zorla" not in argv:
            print("Son nöbet %d dakika önce yapıldı. Şimdi gerek yok." % int(since // 60))
            return
        state["son"] = time.time()
        write_state(state)
        say("Nöbet başladı.")
        if steps is None:
            names = [name for name in STEP_SETTINGS if name != "pool_step"]
            pool_reserve = min(POOL_SECONDS, (deadline - time.monotonic()) / 4)
            for index, name in enumerate(names):
                # Give each later step a chance even when an earlier one uses its budget.
                later = len(names) - index - 1
                run_step(name, deadline - FINISH_SECONDS - pool_reserve - later)
        else:
            for step in steps:
                try:
                    step(state)
                except Exception as err:
                    say(f"DİKKAT: {step.__name__} adımı hata verdi: {str(err)[:160]}")
            write_state(state)


def main(argv=None, steps=None):
    argv = sys.argv[1:] if argv is None else argv
    # Agents may run with no locale; the messages are Turkish, so force UTF-8 on the output.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    started = time.monotonic()
    previous = signal.signal(signal.SIGTERM, stop_duty)
    try:
        deadline = started + total_seconds()
        try:
            run_duty(argv, steps, deadline)
        except (OSError, TypeError, ValueError):
            say("DİKKAT: Nöbet durumu okunamadı veya yazılamadı.")
        if steps is None and not run_step("pool_step", deadline - FINISH_SECONDS):
            say("Hesap havuzu durumu bilinmiyor.")
    except DutyInterrupted:
        say("DİKKAT: Nöbet durduruldu. Sıradaki adımlar atlandı.")
        say("Hesap havuzu durumu bilinmiyor.")
        return 128 + signal.SIGTERM
    finally:
        try:
            say("Nöbet bitti.")
        finally:
            signal.signal(signal.SIGTERM, previous)
    return 0


class DutyInterrupted(BaseException):
    """Cancel the supervisor and clean up its current worker."""


def stop_duty(signum, frame):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise DutyInterrupted


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--adim" and sys.argv[2] in STEP_SETTINGS:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
        try:
            STEP_SETTINGS[sys.argv[2]][0]({})
        except Exception:
            sys.exit(1)
    else:
        sys.exit(main())
