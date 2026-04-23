import subprocess
import requests
import time

def start_container(memory_limit_gb, cpu_cores):
    cmd = [
        "docker", "run", "-d",
        "--name", "virtuoso-test",
        "--memory", f"{memory_limit_gb}g",
        "--cpus", str(cpu_cores),
        "--tty",
        "--env", "DBA_PASSWORD=dba",
        "--env", "DAV_PASSWORD=dba",
        "-p", "1111:1111",
        "-p", "8890:8890",
        "-v", "/home/ubuntu/experiment/database:/database",
        "openlink/virtuoso-opensource-7:latest"
    ]

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    stdout, stderr = process.communicate(timeout=30)

    if process.returncode != 0:
        raise RuntimeError(stderr.strip())

    print(f"[DOCKER] container id: {stdout.strip()}")
    
#remove and clear container
def reset_container():
    subprocess.run(
        ["docker", "rm", "-f", "virtuoso-test"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

def is_container_running(name):
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", name],
        capture_output=True,
        text=True
    )
    return result.returncode == 0 and result.stdout.strip() == "true"

#check if query can be used
def wait_until_http_ready(timeout=600):
    url = "http://localhost:8890/"
    start = time.time()

    while time.time() - start < timeout:
        if not is_container_running("virtuoso-test"):
            raise RuntimeError("Container exited before HTTP ready")
        try:
            r = requests.get(url, timeout=3)
            if r.status_code < 500:
                return True
        except requests.RequestException:
            pass

        time.sleep(2)

    raise TimeoutError("Virtuoso HTTP not ready")