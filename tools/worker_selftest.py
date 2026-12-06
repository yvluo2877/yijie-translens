import io, sys, os, time
sys.path.insert(0, os.getcwd())
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
from PySide6.QtCore import QCoreApplication, QTimer
from shiyi.capture import find_steam_window
from shiyi.worker import TranslationWorker

found = find_steam_window()
hwnd = found[0]
app = QCoreApplication(sys.argv)
state = {"round": 0, "results": [], "t0": time.time()}

def run_round():
    state["round"] += 1
    w = TranslationWorker("auto", "zh-CN", mode="window", target_hwnd=hwnd, provider="mymemory")
    w.result_ready.connect(lambda box, text: state["results"].append((state["round"], text, round(time.time()-state["t0"], 1))))
    w.progress.connect(lambda d, t: print(f"  progress {d}/{t}"))
    w.finished_status.connect(lambda s: print("  status:", s))
    w.finished_error.connect(lambda e: (print("ERROR:", e), app.quit()))
    def done():
        print(f"round {state['round']} done in {time.time()-state['t0']:.1f}s, total results={len(state['results'])}")
        if state["round"] < 2:
            w.deleteLater(); run_round()
        else:
            for r, t, dt in state["results"][:25]:
                print(f"  r{r} +{dt}s {t[:60]}")
            app.quit()
    w.batch_done.connect(done)
    state["worker"] = w
    w.start()

QTimer.singleShot(150000, lambda: (print("TIMEOUT"), app.quit()))
run_round()
app.exec()
