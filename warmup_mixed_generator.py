import json
import random
import os


# Configuration
light_file = "/home/ubuntu/experiment/workload/light.json"
heavy_file = "/home/ubuntu/experiment/workload/heavy.json"

mixed_file = "/home/ubuntu/experiment/workload/mixed.json"
warmup_file = "/home/ubuntu/experiment/workload/warmup.json"

mixed_total = 192
warmup_k = 24
random_seed = 42

# mixed_order_mode:
# interleave
# shuffle
mixed_order_mode = "interleave"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def dispersed_sample(items, k):
    """
    Sample k items evenly across the input list.
    Keeps the selection spread out instead of only taking from one part.
    """
    n = len(items)

    if k <= 0 or n == 0:
        return []

    if k >= n:
        return items[:]

    selected = []
    step = n / k

    for i in range(k):
        idx = int(i * step)
        if idx >= n:
            idx = n - 1
        selected.append(items[idx])

    return selected


def make_mixed(light_items, heavy_items, total_count, seed=42, order_mode="interleave"):
    """
    Build mixed workload with 50% light and 50% heavy.
    """
    random.seed(seed)

    if total_count % 2 != 0:
        raise ValueError("mixed_total must be an even number for 50/50 mixing.")

    half = total_count // 2

    if len(light_items) < half:
        raise ValueError(f"Not enough light queries: need {half}, have {len(light_items)}")

    if len(heavy_items) < half:
        raise ValueError(f"Not enough heavy queries: need {half}, have {len(heavy_items)}")

    light_sample = random.sample(light_items, half)
    heavy_sample = random.sample(heavy_items, half)

    if order_mode == "interleave":
        random.shuffle(light_sample)
        random.shuffle(heavy_sample)

        mixed = []
        for l, h in zip(light_sample, heavy_sample):
            mixed.append(l)
            mixed.append(h)

        return mixed

    if order_mode == "shuffle":
        mixed = light_sample + heavy_sample
        random.shuffle(mixed)
        return mixed

    raise ValueError("mixed_order_mode must be 'interleave' or 'shuffle'")


def make_warmup(light_items, k, seed=42):
    """
    Build warmup workload from light queries using dispersed sampling.
    Then shuffle slightly so execution order is not monotonic.
    """
    sampled = dispersed_sample(light_items, k)
    random.seed(seed)
    random.shuffle(sampled)
    return sampled


if __name__ == "__main__":
    light_list = load_json(light_file)
    heavy_list = load_json(heavy_file)

    mixed_list = make_mixed(
        light_items=light_list,
        heavy_items=heavy_list,
        total_count=mixed_total,
        seed=random_seed,
        order_mode=mixed_order_mode,
    )

    warmup_list = make_warmup(
        light_items=light_list,
        k=warmup_k,
        seed=random_seed,
    )

    save_json(mixed_file, mixed_list)
    save_json(warmup_file, warmup_list)

    print("Saved:", mixed_file)
    print("Mixed size:", len(mixed_list))
    print("Mixed order mode:", mixed_order_mode)

    print("Saved:", warmup_file)
    print("Warmup size:", len(warmup_list))