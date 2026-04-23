import itertools
import json

def load_config(path):
    with open(path, "r") as f:
        return json.load(f)

def generate_experiment_configs(config_json, concurrency_mode=True, concurrency_multipliers_mode=False):
    hardware_profiles = config_json["hardware_profiles"]
    query_workloads = config_json["query_workloads"]
    concurrencies = config_json["concurrency_fixed"]
    experiment_rounds = config_json["experiment_rounds"]
    if concurrency_multipliers_mode:
        concurrencies = config_json["concurrency_multipliers"]
    if concurrency_mode == False:
        concurrencies = [1]

    timeout = config_json["timeout_seconds"]
    
    experiments = []
    for _ in range(experiment_rounds):
        for hw, qw, conc in itertools.product(
            hardware_profiles, query_workloads, concurrencies
        ):
            cpu = hw["cpu_limit"]
            mem = hw["memory_limit_gb"]
            concurrency = conc
            if concurrency_multipliers_mode:
                concurrency = cpu * conc
            exp = {
                "cpu_limit": cpu,
                "memory_limit_gb": mem,
                "query_file": f"workload/{qw}",
                "concurrency": concurrency,
                "timeout_seconds": timeout
            }

            experiments.append(exp)

    return experiments