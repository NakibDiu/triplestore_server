from datetime import datetime
import json
import time
import requests
import numpy as np
import csv
import os
import aiohttp
import asyncio
import subprocess
from db import ensure_database_ready, render_virtuoso_ini
from docker import reset_container, start_container, wait_until_http_ready
from tqdm import tqdm

WARMUP_RUNS = 1
SUMMARY_FIELDS = [
    "run_id",
    "experiment_name",
    "query_file",
    "concurrency",
    "timeout_seconds",
    "cpu_limit",
    "memory_limit_gb",
    "run_status",
    "failure_stage",
    "failure_type",
    "error_message",
    "completed_requests",
    "completion_rate",
    "strict_mode",
    "total_requests",
    "success_count",
    "timeout_count",
    "error_count",
    "not_completed_count",
    "success_rate",
    "error_rate",
    "avg_latency_ms",
    "min_latency_ms",
    "max_latency_ms",
    "p50_latency_ms",
    "p95_latency_ms",
    "p99_latency_ms",
    "total_duration_ms",
    "throughput_qps"
]

def is_retryable_error(e):
    msg = str(e).lower()

    # Network / Other errors
    transient_keywords = [
        "connection refused",
        "connection reset",
        "connection aborted",
        "timed out",
        "timeout",
        "temporarily unavailable",
        "remote end closed connection",
    ]
    if any(k in msg for k in transient_keywords):
        return True

    # HTTP 5XX
    if hasattr(e, "response") and e.response is not None:
        if e.response.status_code >= 500:
            return True

    # Container error
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", "virtuoso-test"],
        capture_output=True,
        text=True
    )
    if result.returncode != 0 or result.stdout.strip() != "true":
        return True

    return False

def get_disk_write_sectors(device="vda"):
    with open("/proc/diskstats", "r") as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 14 and parts[2] == device:
                return int(parts[9])  # sectors written
    raise ValueError(f"Device {device} not found")

def wait_for_io_settle(device="vda", interval=5, stable_rounds=3, threshold=2048):
    stable_count = 0
    last = get_disk_write_sectors(device)

    while stable_count < stable_rounds:
        time.sleep(interval)
        current = get_disk_write_sectors(device)
        delta = current - last
        print(f"[IO] write delta: {delta} sectors / {interval}s")

        if delta < threshold:
            stable_count += 1
        else:
            stable_count = 0

        last = current

    print("[IO] disk activity settled.")

def run_single_experiment(config, strict_mode, concurrency_mode):
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    experiment_name = build_experiment_name(config)
    failure_stage = None
    
    print(f"\n=== Experiment {experiment_name} ===")
    
    try:
        failure_stage = "setup"
        
        print("[SETUP] reseting container...")
        reset_container()
        
        ensure_database_ready(strict_mode)
        
        print("[SETUP] rendering virtuoso.ini...")

        render_virtuoso_ini(config)
        
        wait_for_io_settle(device="vda")
        
        print("[SETUP] starting container...")
        start_container(config["memory_limit_gb"], config["cpu_limit"])
        
        print("[SETUP] waiting for HTTP ready...")
        wait_until_http_ready()

        print("[SETUP] running warmup...")
        run_warmup("workload/warmup.json", config["timeout_seconds"], concurrency_mode=concurrency_mode)

        failure_stage = "workload"
        
        print("[WORKLOAD] executing queries...")
        workload_output = execute_workload(
            query_file=config["query_file"],
            concurrency=config["concurrency"],
            timeout_seconds=config["timeout_seconds"],
            collect_metrics=True,
            concurrency_mode=concurrency_mode
        )
        
        results = workload_output["results"]
        summary = summarize_results(results)
        summary.update({
            "run_id": run_id,
            "experiment_name": experiment_name,
            "query_file": config["query_file"],
            "concurrency": config["concurrency"],
            "timeout_seconds": config["timeout_seconds"],
            "cpu_limit": config["cpu_limit"],
            "memory_limit_gb": config["memory_limit_gb"],
            "run_status": "interrupted" if workload_output["interrupted"] else "completed",
            "failure_stage": "workload" if workload_output["interrupted"] else None,
            "error_message": workload_output["interrupt_error"],
            "completed_requests": sum(1 for r in results if r["status"] != "not_completed"),
            "completion_rate": (
                sum(1 for r in results if r["status"] != "not_completed") / len(results)
                if results else 0
            ),
            "strict_mode": strict_mode
        })
        
        print(f"[DONE] status={summary['run_status']}")
        return results, summary
    except Exception as e:
        print(f"[FAILED] stage={failure_stage}, error={e}")
        
        summary = {
            "run_id": run_id,
            "experiment_name": experiment_name,
            "query_file": config["query_file"],
            "concurrency": config["concurrency"],
            "timeout_seconds": config["timeout_seconds"],
            "cpu_limit": config["cpu_limit"],
            "memory_limit_gb": config["memory_limit_gb"],
            "run_status": "failed",
            "failure_stage": failure_stage,
            "failure_type": type(e).__name__,
            "error_message": str(e),
            "total_requests": 0,
            "completed_requests": 0,
            "completion_rate": 0,
            "strict_mode": strict_mode
        }

        return [], summary

def build_experiment_name(config):
    query_name = os.path.splitext(os.path.basename(config["query_file"]))[0]
    mem = str(config["memory_limit_gb"])
    cpu = str(config["cpu_limit"]).replace(".0", "")
    conc = config["concurrency"]

    return f"c{cpu}_m{mem}_{query_name}_q{conc}"

def run_warmup(query_file, timeout_seconds, concurrency_mode):
    for _ in range(WARMUP_RUNS):
        execute_workload(
            query_file=query_file,
            concurrency=1,
            timeout_seconds=timeout_seconds,
            collect_metrics=False,
            concurrency_mode=concurrency_mode
        )

def load_queries(query_file):
    with open(query_file, "r", encoding="utf-8") as f:
        return json.load(f)

async def execute_single_query(session, query_text, timeout_seconds):
    url = "http://localhost:8890/sparql"
    params = {"query": query_text}
    headers = {"Accept": "application/sparql-results+json"}

    start_dt = datetime.now()
    start = time.time()

    try:
        async with session.get(url, params=params, headers=headers, timeout=timeout_seconds) as response:
            end = time.time()
            end_dt = datetime.now()

            response.raise_for_status()
            data = await response.json()
            result_size = len(data.get("results", {}).get("bindings", []))

            return {
                "start_time": start_dt.isoformat(),
                "end_time": end_dt.isoformat(),
                "latency_ms": (end - start) * 1000,
                "http_status": response.status,
                "result_size": result_size,
                "status": "success",
                "error_type": None,
                "error_message": None
            }

    except asyncio.TimeoutError as e:
        end = time.time()
        end_dt = datetime.now()
        return {
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "latency_ms": (end - start) * 1000,
            "http_status": None,
            "result_size": None,
            "status": "timeout",
            "error_type": "timeout",
            "error_message": str(e)
        }

    except Exception as e:
        if is_retryable_error(e):
            raise

        end = time.time()
        end_dt = datetime.now()
        return {
            "start_time": start_dt.isoformat(),
            "end_time": end_dt.isoformat(),
            "latency_ms": (end - start) * 1000,
            "http_status": None,
            "result_size": None,
            "status": "error",
            "error_type": type(e).__name__,
            "error_message": str(e)
        }

def save_query_results(results, run_id):
    os.makedirs("results/queries", exist_ok=True)
    file_path = f"results/queries/query_{run_id}.csv"

    with open(file_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)

def summarize_results(results):
    total_requests = len(results)
    success_count = sum(1 for r in results if r["status"] == "success")
    timeout_count = sum(1 for r in results if r["status"] == "timeout")
    error_count = sum(1 for r in results if r["status"] == "error")
    not_completed_count = sum(1 for r in results if r["status"] == "not_completed")

    latencies = [r["latency_ms"] for r in results if r["status"] == "success"]

    p50 = np.percentile(latencies, 50) if latencies else None
    p95 = np.percentile(latencies, 95) if latencies else None
    p99 = np.percentile(latencies, 99) if latencies else None

    completed_results = [
        r for r in results
        if r["start_time"] is not None and r["end_time"] is not None
    ]

    if completed_results:
        start_times = [datetime.fromisoformat(r["start_time"]) for r in completed_results]
        end_times = [datetime.fromisoformat(r["end_time"]) for r in completed_results]
        total_duration_ms = (max(end_times) - min(start_times)).total_seconds() * 1000
    else:
        total_duration_ms = None

    throughput_qps = (
        success_count / (total_duration_ms / 1000)
        if total_duration_ms and total_duration_ms > 0
        else None
    )

    return {
        "total_requests": total_requests,
        "success_count": success_count,
        "timeout_count": timeout_count,
        "error_count": error_count,
        "not_completed_count": not_completed_count,
        "success_rate": success_count / total_requests if total_requests else 0,
        "error_rate": (error_count + timeout_count + not_completed_count) / total_requests if total_requests else 0,
        "avg_latency_ms": sum(latencies) / len(latencies) if latencies else None,
        "min_latency_ms": min(latencies) if latencies else None,
        "max_latency_ms": max(latencies) if latencies else None,
        "p50_latency_ms": p50,
        "p95_latency_ms": p95,
        "p99_latency_ms": p99,
        "total_duration_ms": total_duration_ms,
        "throughput_qps": throughput_qps,
    }

def save_summary(summary):
    os.makedirs("results", exist_ok=True)
    
    file_path = "results/summary.csv"
    file_exists = os.path.exists(file_path)

    with open(file_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)

        if not file_exists:
            writer.writeheader()
        row = {k: summary.get(k) for k in SUMMARY_FIELDS}
        writer.writerow(row)

async def execute_workload_async(query_file, concurrency, timeout_seconds, collect_metrics, concurrency_mode):
    queries = load_queries(query_file)

    connector_limit = concurrency if concurrency_mode else 1
    connector = aiohttp.TCPConnector(limit=connector_limit)

    async with aiohttp.ClientSession(connector=connector) as session:
        interrupted = False
        interrupt_error = None
        results = []

        if concurrency_mode:
            semaphore = asyncio.Semaphore(concurrency)

            async def run_one(i, q):
                async with semaphore:
                    result = await execute_single_query(session, q["query_text"], timeout_seconds)
                    result["query_id"] = q["query_id"]
                    result["query_text"] = q["query_text"]
                    result["request_id"] = i
                    return i, result

            tasks = [
                asyncio.create_task(run_one(i, q))
                for i, q in enumerate(queries)
            ]

            results_map = {}

            for finished_task in tqdm(
                asyncio.as_completed(tasks),
                total=len(tasks),
                desc="Queries"
            ):
                try:
                    i, result = await finished_task
                    results_map[i] = result

                except Exception as e:
                    interrupted = True
                    if interrupt_error is None:
                        interrupt_error = str(e)

            for i, q in enumerate(queries):
                if i in results_map:
                    results.append(results_map[i])
                else:
                    results.append({
                        "query_id": q["query_id"],
                        "query_text": q["query_text"],
                        "request_id": i,
                        "start_time": None,
                        "end_time": None,
                        "latency_ms": None,
                        "http_status": None,
                        "result_size": None,
                        "status": "not_completed",
                        "error_type": "interrupted",
                        "error_message": interrupt_error
                    })

        else:
            for i, q in enumerate(tqdm(queries, total=len(queries), desc="Queries")):
                try:
                    result = await execute_single_query(session, q["query_text"], timeout_seconds)
                    result["query_id"] = q["query_id"]
                    result["query_text"] = q["query_text"]
                    result["request_id"] = i
                    results.append(result)

                except Exception as e:
                    interrupted = True
                    if interrupt_error is None:
                        interrupt_error = str(e)

                    results.append({
                        "query_id": q["query_id"],
                        "query_text": q["query_text"],
                        "request_id": i,
                        "start_time": None,
                        "end_time": None,
                        "latency_ms": None,
                        "http_status": None,
                        "result_size": None,
                        "status": "not_completed",
                        "error_type": "interrupted",
                        "error_message": str(e)
                    })

        return {
            "results": results,
            "interrupted": interrupted,
            "interrupt_error": interrupt_error
        }

def execute_workload(query_file, concurrency, timeout_seconds, collect_metrics, concurrency_mode=True):
    return asyncio.run(
        execute_workload_async(
            query_file=query_file,
            concurrency=concurrency,
            timeout_seconds=timeout_seconds,
            collect_metrics=collect_metrics,
            concurrency_mode=concurrency_mode
        )
    )