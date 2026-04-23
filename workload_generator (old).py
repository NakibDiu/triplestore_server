import pandas as pd
import json
import random
import os

input_file = "/home/ubuntu/experiment/train_sampled.tsv"
output_dir = "/home/ubuntu/experiment/workload"
paths = {
    "light": f"{output_dir}/light.json",
    "heavy": f"{output_dir}/heavy.json",
    "mixed": f"{output_dir}/mixed.json",
    "warmup": f"{output_dir}/warmup.json",
}

# Configuration
top_k = 192
mixed_k_each = 96
warmup_k = 16
min_latency_threshold = 1.0
max_latency_threshold = 12.0

# Add your known bad query IDs here
bad_query_ids = {
    # "http://lsq.aksw.org/additionalWikidata18693",
    # "http://lsq.aksw.org/additionalWikidataXXXXX",
}

# Fix random seed for reproducibility
random.seed(42)

# Load data
df = pd.read_csv(input_file, sep="\t")

# Convert decimal strings with commas to floats
for col in ["mean_latency", "min_latency", "max_latency"]:
    df[col] = df[col].astype(str).str.replace(",", ".", regex=False)
    df[col] = pd.to_numeric(df[col], errors="coerce")

# Remove rows with missing latency
df = df.dropna(subset=["mean_latency"]).copy()

# Remove queries with missing result size
df = df.dropna(subset=["resultset_0"]).copy()

# Keep only queries within the selected latency range
df = df[
    (df["mean_latency"] >= min_latency_threshold) &
    (df["mean_latency"] <= max_latency_threshold)
].copy()

# Normalize query text and remove duplicates
df["query_norm"] = (
    df["queryString"]
    .astype(str)
    .str.replace(r"\s+", " ", regex=True)
    .str.strip()
)
df = df.drop_duplicates(subset=["query_norm"]).copy()

# Remove known bad queries by query_id
df = df[~df["id"].isin(bad_query_ids)].copy()

# Safe converters
def safe_int(value):
    if pd.isna(value):
        return 0
    return int(value)

def safe_float(value):
    if pd.isna(value):
        return 0.0
    return float(value)

# Reorder items so values are not concentrated at the top
def interleave_list(items):
    result = []
    left = 0
    right = len(items) - 1

    while left <= right:
        if right >= left:
            result.append(items[right])
            right -= 1
        if left <= right:
            result.append(items[left])
            left += 1

    return result

# Print filtered statistics
print("Total queries after filtering:", len(df))
print("Min latency:", df["mean_latency"].min())
print("10% quantile:", df["mean_latency"].quantile(0.1))
print("30% quantile:", df["mean_latency"].quantile(0.3))
print("50% quantile:", df["mean_latency"].median())
print("70% quantile:", df["mean_latency"].quantile(0.7))
print("90% quantile:", df["mean_latency"].quantile(0.9))
print("Max latency:", df["mean_latency"].max())

# Sort by latency in ascending order
df_sorted = df.sort_values(by="mean_latency", ascending=True).reset_index(drop=True)

# Select light queries
light_df = df_sorted.head(top_k).copy()

# Select heavy queries
heavy_df = df_sorted.tail(top_k).sort_values(by="mean_latency", ascending=False).copy()

print("\nSelected queries:")
print("Light:", len(light_df))
print("Heavy:", len(heavy_df))

# Convert one row to JSON format
def to_json(row):
    return {
        "query_id": row["id"],
        "query_text": row["queryString"],
        "performance": {
            "mean_latency": safe_float(row["mean_latency"]),
            "min_latency": safe_float(row["min_latency"]),
            "max_latency": safe_float(row["max_latency"]),
            "timeouts": safe_int(row["time_outs"]),
            "result_size": safe_int(row["resultset_0"])
        },
        "structure": {
            "triple_count": safe_int(row["triple_count"]),
            "join_count": safe_int(row["join_count"]),
            "filter_count": safe_int(row["filter_count"]),
            "left_join_count": safe_int(row["left_join_count"]),
            "union_count": safe_int(row["union_count"])
        },
        "path_features": {
            "zero_or_more": safe_int(row["ZeroOrMore"]),
            "one_or_more": safe_int(row["OneOrMore"]),
            "zero_or_one": safe_int(row["zeroOrOne"]),
            "complex_path": safe_int(row["ComplexPath"])
        }
    }

# Build light and heavy lists
light_list = [to_json(row) for _, row in light_df.iterrows()]
heavy_list = [to_json(row) for _, row in heavy_df.iterrows()]

# Reorder lists so values are not concentrated at the top
light_list = interleave_list(light_list)
heavy_list = interleave_list(heavy_list)

# Create mixed workload: 96 light + 96 heavy = 192 total
light_sample_for_mixed = random.sample(light_list, min(mixed_k_each, len(light_list)))
heavy_sample_for_mixed = random.sample(heavy_list, min(mixed_k_each, len(heavy_list)))
mixed_list = light_sample_for_mixed + heavy_sample_for_mixed
random.shuffle(mixed_list)

# Create warm-up workload from light queries only
warmup_list = random.sample(light_list, min(warmup_k, len(light_list)))
random.shuffle(warmup_list)

# Create workload folder when it doesn't exist
os.makedirs(output_dir, exist_ok=True)

# Save JSON files
with open(paths["light"], "w", encoding="utf-8") as f:
    json.dump(light_list, f, indent=2, ensure_ascii=False)

with open(paths["heavy"], "w", encoding="utf-8") as f:
    json.dump(heavy_list, f, indent=2, ensure_ascii=False)

with open(paths["mixed"], "w", encoding="utf-8") as f:
    json.dump(mixed_list, f, indent=2, ensure_ascii=False)

with open(paths["warmup"], "w", encoding="utf-8") as f:
    json.dump(warmup_list, f, indent=2, ensure_ascii=False)

print("\nSaved light.json, heavy.json, mixed.json, warmup.json")
print("Warm-up size:", len(warmup_list))