"""단일 인스턴스 제한 테스트.

Windows 뮤텍스 경로는 이 환경(Linux)에서 실행할 수 없어 flock 경로와
main() 연결만 검증한다. 뮤텍스 자체는 OS가 프로세스 종료 시 풀어 주므로
비정상 종료 후 재실행이 막히지 않는다.
"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("SC_ALLOW_MULTI_INSTANCE", None)

import sc_pad_control as spc

fails = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)


with tempfile.TemporaryDirectory() as td:
    lock = os.path.join(td, "test.lock")

    # 첫 획득 성공, 같은 락 재획득은 실패 (두 번째 인스턴스 차단)
    check("first acquire", spc._acquire_single_instance(lock_path=lock) is True)
    check("second acquire blocked",
          spc._acquire_single_instance(lock_path=lock) is False)

    # 다른 프로세스가 잡고 있으면 차단, 그 프로세스가 죽으면 다시 획득 가능
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl,sys,time;"
         "fh=open(sys.argv[1],'a+');"
         "fcntl.flock(fh, fcntl.LOCK_EX);"
         "print('locked', flush=True); time.sleep(30)", lock],
        stdout=subprocess.PIPE, text=True)
    try:
        # 위에서 이 프로세스가 이미 잡고 있으므로 먼저 놓는다
        spc._SINGLE_INSTANCE_HANDLE.close()
        spc._SINGLE_INSTANCE_HANDLE = None
        holder.stdout.readline()
        check("blocked while other process holds",
              spc._acquire_single_instance(lock_path=lock) is False)
    finally:
        holder.kill()
        holder.wait()
    check("acquire after holder death (no stale lock)",
          spc._acquire_single_instance(lock_path=lock) is True)
    spc._SINGLE_INSTANCE_HANDLE.close()
    spc._SINGLE_INSTANCE_HANDLE = None

# 개발용 우회 환경변수
os.environ["SC_ALLOW_MULTI_INSTANCE"] = "1"
check("env bypass", spc._acquire_single_instance(lock_path="/nonexistent/x") is True)
del os.environ["SC_ALLOW_MULTI_INSTANCE"]

# main()이 단일 인스턴스 검사를 거치는지 (소스 연결 확인)
src = open(spc.__file__, encoding="utf-8").read()
main_body = src[src.index("def main():"):]
check("main checks single instance",
      "_acquire_single_instance()" in main_body
      and "_notify_already_running()" in main_body)
check("windows mutex path present",
      "CreateMutexW" in src and "ERROR_ALREADY_EXISTS" in src
      or "183" in src)

print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
