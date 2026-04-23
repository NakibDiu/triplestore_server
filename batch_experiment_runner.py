import json
import os
import subprocess
from configs_generator import load_config, generate_experiment_configs
from single_experiment_runner import run_single_experiment, save_summary, save_query_results

# run all experiments
def run_all_experiments(config_path="experiments.json"):
    config_json = load_config(config_path)
    strict_mode = config_json["strict_mode"]
    concurrency_mode = config_json["concurrency_mode"]
    concurrency_multipliers_mode = config_json["concurrency_multipliers_mode"]
    print(f"[MODE] strict_mode={strict_mode}, concurrency_mode={concurrency_mode}, concurrency_multipliers_mode={concurrency_multipliers_mode}")
    experiment_list = generate_experiment_configs(config_json, concurrency_mode, concurrency_multipliers_mode)
    print(f"[EXPERIMENT COUNT] {len(experiment_list)}")
    
    for i, config in enumerate(experiment_list, start=1):
        print(f"\n=== Running experiment {i}/{len(experiment_list)} ===")
        print(config)
        results, summary = run_single_experiment(config, strict_mode, concurrency_mode)
        save_summary(summary)

        if results:
            save_query_results(results, summary["run_id"])

        print(f"=== Finished experiment {i}/{len(experiment_list)}: {summary['run_status']} ===")

if __name__ == "__main__":
    run_all_experiments()