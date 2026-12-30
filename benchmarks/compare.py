"""Run the same redis-benchmark commands on three private loopback servers."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import statistics
import subprocess
import tempfile
import time

import redis

def capture(cmd, **kw):
    result = subprocess.run(cmd, capture_output=True, timeout=120, text=True, **kw)
    if result.returncode:
        raise RuntimeError((cmd[0], result.stderr[-500:],result.stdout[-200:]))
    return result.stdout.strip()

def choose_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def bench(engine, binary, port, cpus, depth, count, cwd, only_get=False):
    name = str(binary)
    command = [name, "serve", "-p", str(port)] if engine == "BloodKV" else [
        name, "--bind", "127.0.0.1", "--port", str(port), "--save", "",
        "--appendonly", "no", "--loglevel", "warning"]
    proc = subprocess.Popen(["taskset", "-c", str(cpus[0]), *command],
                            cwd=cwd, stdout=subprocess.DEVNULL)
    db = redis.Redis(host="127.0.0.1", port=port, socket_timeout=5)
    try:
        for attempt in range(150):
            if proc.poll() is not None:
                raise RuntimeError(engine+" could not start")
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(.02)
        else:
            raise RuntimeError("timeout during startup")
        assert db.dbsize() == 0
        payload = "a" * 64
        keys = [f"bench:{i:012}" for i in range(10000)]
        for at in range(0, len(keys), 100):
            pipe = db.pipeline(transaction=False)
            for key in keys[at:at+100]:
                pipe.set(key, payload)
            assert all(pipe.execute())
        assert db.dbsize() == len(keys)
        results = {}
        for task, args in [("SET", ["SET", "bench:__rand_int__", payload]),
                           ("GET", ["GET", "bench:__rand_int__"]),
                           ("INCR", ["INCR", "counter"])]:
            if only_get and task != "GET":
                continue
            for size in [min(9600, count), count]:
                cmd = ["taskset", "-c", str(cpus[1]), "redis-benchmark", "-h",
                       "127.0.0.1", "-p", str(port), "-c", "20", "-P", str(depth),
                       "-r", "10000", "-n", str(size), "--csv", *args]
                data = capture(cmd)
                rows = list(csv.DictReader(io.StringIO(data)))
                assert len(rows) == 1 and float(rows[0]["rps"]) > 0, data[:200]
                results[task] = {k:float(v) for k,v in rows[0].items() if k!="test"}
                if task == "INCR":
                    assert db.get("counter") == str(size).encode()
                    assert db.delete("counter") == 1
        assert db.dbsize() == 10000
        for at in range(0, len(keys), 100):
            assert db.mget(keys[at:at+100]) == [payload.encode()] * 100
        return results
    finally:
        db.close()
        proc.terminate()
        proc.wait(8)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True)
    p.add_argument("--redis", default="redis-server")
    p.add_argument("--valkey", default="valkey-server")
    p.add_argument("--count", type=int, default=100160)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    if a.count < 10000 or a.count%320 or a.rounds < 1 or Path(a.out).exists():
        p.error("use a new path, positive rounds and count divisible by 320 (at least 10,000)")
    programs = {"BloodKV":str(Path(a.binary).resolve()), "Redis":shutil.which(a.redis),
                "Valkey":shutil.which(a.valkey)}
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus)<2:
        p.error("two logical CPUs are required")
    cpu_pair = [cpus[0], cpus[-1]]
    versions = {key:capture([path,"--version"]) for key,path in programs.items() if key!="BloodKV"}
    versions["BloodKV SHA256"] = hashlib.sha256(Path(programs["BloodKV"]).read_bytes()).hexdigest()
    versions["client"] = capture(["redis-benchmark","--version"])
    versions["kernel"] = platform.release()
    report = {"versions":versions,"cpus":cpu_pair,"requests":a.count,"rounds":[]}
    print(versions,flush=True)
    names=list(programs)
    for depth in [1,16]:
        for i in range(a.rounds):
            order=names[i%3:]+names[:i%3]
            if i%6>=3:
                order.reverse()
            for name in order:
                with tempfile.TemporaryDirectory(prefix="bkv-compare-") as tmp:
                    results=bench(name,programs[name],choose_port(),cpu_pair,depth,a.count,tmp)
                report["rounds"].append({"pipeline":depth,"round":i+1,"engine":name,"results":results})
                print(depth, i+1, name, [round(r["rps"]) for r in results.values()],flush=True)
    with open(a.out,"x") as out:
        json.dump(report,out,indent=2)
        out.write("\n")
    for depth in (1,16):
        for name in names:
            records=[x["results"] for x in report["rounds"] if x["engine"]==name and x["pipeline"]==depth]
            print(depth,name,"median",*[round(statistics.median(r[t]["rps"] for r in records)) for t in ("SET","GET","INCR")])

if __name__=="__main__":
    main()
