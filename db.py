import subprocess
import configparser
import os
import shutil
import time
import math
from tqdm import tqdm
import threading

src_dir = "/data/wikidata/base/database"
dst_dir = "database"
TEMPLATE_PATH = "/home/ubuntu/experiment/virtuoso_template.ini"
OUTPUT_PATH = "/home/ubuntu/experiment/database/virtuoso.ini"

def restore_temp_file():
    src = "/data/wikidata/base/database/virtuoso-temp.db"
    dst = "database/virtuoso-temp.db"

    if os.path.exists(src):
        shutil.copy2(src, dst)
        print("[DB] restored virtuoso-temp.db from baseline")

def ensure_database_ready(strict_mode=True):
    if strict_mode:
        prepare_database()
    else:
        if not os.path.exists(dst_dir):
            print("[DB] database directory not found, copying baseline database...")
            prepare_database()
        else:
            print("[DB] reusing existing database directory...")
            clean_runtime_files()
            restore_temp_file()

def prepare_database():
    
    if os.path.exists(dst_dir):
        print("Removing old database...")
        shutil.rmtree(dst_dir)

    print("Copying fresh database...")
    copy_database_with_progress(src_dir, dst_dir)

def copy_database_with_progress(src_dir, dst_dir):
    src_db = os.path.join(src_dir, "virtuoso.db")
    dst_db = os.path.join(dst_dir, "virtuoso.db")

    total_size = os.path.getsize(src_db)

    def copy():
        shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)

    t = threading.Thread(target=copy, daemon=True)
    t.start()

    with tqdm(total=total_size, unit="B", unit_scale=True, desc="Copying DB") as pbar:
        last_size = 0
        while t.is_alive():
            if os.path.exists(dst_db):
                current_size = os.path.getsize(dst_db)
                pbar.update(current_size - last_size)
                last_size = current_size
            time.sleep(1)

        if os.path.exists(dst_db):
            current_size = os.path.getsize(dst_db)
            pbar.update(current_size - last_size)

    print("Database file reached 100%, waiting for remaining files...")
    t.join()
    print("Database copy finished.")

def clean_runtime_files():
    db_dir = "database"
    files_to_remove = [
        "virtuoso.lck",
        "virtuoso.pxa",
        "virtuoso.trx",
        "virtuoso.ini"
    ]
    for fname in files_to_remove:
        path = os.path.join(db_dir, fname)
        if os.path.exists(path):
            os.remove(path)

def get_db_size_gb(db_path="/home/ubuntu/experiment/database/virtuoso.db"):
    """
    Return the database file size in GB.
    """
    size_bytes = os.path.getsize(db_path)
    size_gb = size_bytes / (1024 ** 3)
    return math.ceil(size_gb)

def get_effective_db_size_gb(db_path):
    size_bytes = os.path.getsize(db_path)
    size_gb = size_bytes / (1024 ** 3)
    return math.ceil(size_gb)

def build_dynamic_values(config, db_path):
    memory_gb = config["memory_limit_gb"]
    cpu = config["cpu_limit"]
    timeout = config["timeout_seconds"]

    db_size_gb = get_effective_db_size_gb(db_path)

    number_of_buffers = int(memory_gb * 0.6 * 1024**3 / 8192)
    number_of_buffers = (number_of_buffers // 100000) * 100000

    max_dirty_buffers = int(number_of_buffers * 0.75)

    max_checkpoint_remap = int(db_size_gb * 0.25 * 1024**3 / 8192)
    max_checkpoint_remap = (max_checkpoint_remap // 100000) * 100000

    return {
        "NumberOfBuffers": number_of_buffers,
        "MaxDirtyBuffers": max_dirty_buffers,
        "MaxCheckpointRemap": max_checkpoint_remap,
        "ThreadsPerQuery": cpu,
        "AsyncQueueMaxThreads": cpu,
        "MaxQueryExecutionTime": timeout,
    }

def render_virtuoso_ini(config,
                        template_path=TEMPLATE_PATH,
                        output_path=OUTPUT_PATH,
                        db_path="/home/ubuntu/experiment/database/virtuoso.db"):

    values = build_dynamic_values(config, db_path)

    with open(template_path, "r") as f:
        lines = f.readlines()

    new_lines = []
    current_section = None

    for line in lines:
        stripped = line.strip()

        # detect section
        if stripped.startswith("[") and stripped.endswith("]"):
            current_section = stripped[1:-1]
            new_lines.append(line)
            continue

        if "=" in stripped:
            key = stripped.split("=", 1)[0].strip()

            if key in values:
                value = values[key]
                line = f"{key} = {value}\n"

        new_lines.append(line)

    with open(output_path, "w") as f:
        f.writelines(new_lines)