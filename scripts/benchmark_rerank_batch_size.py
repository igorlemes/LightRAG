#!/usr/bin/env python3
"""
Benchmark: Optimal Batch Size for DeepInfra Reranker

Tests different batch sizes for parallel_deepinfra_rerank to find the
configuration that minimizes total rerank latency.

Usage:
    cd /home/igorlemes/Documentos/aura/LightRAG
    python scripts/benchmark_rerank_batch_size.py

Requires: DEEPINFRA_API_KEY environment variable
"""

import asyncio
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

# Add LightRAG to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent.parent / "backend" / ".env", override=False)
load_dotenv(override=False)

from lightrag.rerank import deepinfra_rerank, parallel_deepinfra_rerank

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BATCH_SIZES = [5, 10, 15, 20, 25, 30, 40, 50, 75, 100]
DOC_COUNTS = [30, 60, 100]
ITERATIONS = 3  # Runs per (batch_size, doc_count) pair
MAX_CONCURRENT = 200  # DeepInfra concurrency limit (user says 200 is fine)
MODEL = "Qwen/Qwen3-Reranker-0.6B"

# Realistic RAG chunk content (synthetic but varied)
SAMPLE_PARAGRAPHS = [
    "The rapid adoption of artificial intelligence in healthcare is transforming how diseases are diagnosed and treated. Machine learning models can now analyze medical images with accuracy comparable to specialist physicians, particularly in radiology and pathology.",
    "Vietnam's economy has experienced remarkable growth over the past three decades, transitioning from a centrally planned system to a market-oriented economy. The country has become one of Southeast Asia's fastest-growing economies with strong manufacturing and export sectors.",
    "Climate change poses unprecedented challenges to global food security. Rising temperatures, changing rainfall patterns, and increased frequency of extreme weather events threaten crop yields in many of the world's most productive agricultural regions.",
    "The development of quantum computing represents a paradigm shift in computational capability. Unlike classical computers that use bits, quantum computers use qubits which can exist in multiple states simultaneously through superposition.",
    "Blockchain technology extends far beyond cryptocurrency applications. Supply chain management, digital identity verification, and decentralized finance are among the many sectors exploring blockchain-based solutions.",
    "The Renaissance period in European history was marked by a profound cultural and intellectual transformation. Artists, scientists, and philosophers challenged medieval conventions and laid the groundwork for modern Western civilization.",
    "Natural language processing has evolved dramatically with the introduction of transformer architectures. Models like BERT and GPT have achieved human-level performance on many language understanding benchmarks.",
    "Sustainable urban development requires integrated approaches that balance economic growth with environmental protection. Smart city technologies, green infrastructure, and public transportation systems are key components.",
    "The human genome project, completed in 2003, provided a comprehensive map of human DNA. This achievement has enabled personalized medicine approaches and accelerated our understanding of genetic diseases.",
    "International trade agreements have reshaped global economic relationships. Free trade zones, tariff reductions, and regulatory harmonization have facilitated the movement of goods and services across borders.",
    "Deep reinforcement learning has achieved remarkable results in game-playing scenarios, from Atari to Go. These advances demonstrate the potential of combining neural networks with trial-and-error learning strategies.",
    "The Industrial Revolution fundamentally changed the nature of work and production. Mechanization, factory systems, and new energy sources transformed agricultural societies into industrial economies.",
    "Ocean acidification threatens marine ecosystems worldwide. As the ocean absorbs excess carbon dioxide from the atmosphere, the pH decreases, affecting coral reefs, shellfish, and the entire marine food chain.",
    "Edge computing brings computation closer to data sources, reducing latency and bandwidth requirements. This approach is particularly valuable for IoT applications, autonomous vehicles, and real-time analytics.",
    "The discovery of CRISPR-Cas9 gene editing technology has revolutionized molecular biology. This tool allows precise modifications to DNA sequences, opening new possibilities for treating genetic disorders.",
]


def generate_synthetic_docs(n: int) -> list[str]:
    """Generate n synthetic RAG chunks with realistic variation."""
    docs = []
    for i in range(n):
        # Pick a random paragraph and add some variation
        base = random.choice(SAMPLE_PARAGRAPHS)
        # Add unique prefix to avoid caching effects
        prefix = f"[Chunk {i + 1}] "
        # Occasionally double the content to simulate longer chunks
        if random.random() < 0.3:
            extra = random.choice(SAMPLE_PARAGRAPHS)
            base = f"{base} Furthermore, {extra.lower()}"
        docs.append(prefix + base)
    return docs


async def benchmark_single(
    query: str,
    documents: list[str],
    batch_size: int,
    api_key: str,
) -> float:
    """Run a single benchmark and return wall-clock time in ms."""
    start = time.perf_counter()
    await parallel_deepinfra_rerank(
        query=query,
        documents=documents,
        batch_size=batch_size,
        top_n=None,  # Get all results
        max_concurrent=MAX_CONCURRENT,
        api_key=api_key,
        model=MODEL,
        enable_chunking=False,  # Raw benchmark, no chunking overhead
    )
    elapsed = (time.perf_counter() - start) * 1000  # ms
    return elapsed


async def run_benchmarks() -> dict:
    """Run all benchmark configurations and return results."""
    api_key = os.getenv("DEEPINFRA_API_KEY")
    if not api_key:
        print("❌ DEEPINFRA_API_KEY not set. Exiting.")
        sys.exit(1)

    query = "What is the economic impact of Vietnam's manufacturing sector on Southeast Asian trade?"

    results = {}  # {doc_count: {batch_size: [latencies]}}
    total_runs = len(DOC_COUNTS) * len(BATCH_SIZES) * ITERATIONS
    run_count = 0

    print(f"🚀 Starting benchmark: {total_runs} total runs")
    print(f"   Doc counts: {DOC_COUNTS}")
    print(f"   Batch sizes: {BATCH_SIZES}")
    print(f"   Iterations per config: {ITERATIONS}")
    print(f"   Max concurrent: {MAX_CONCURRENT}")
    print(f"   Model: {MODEL}")
    print()

    for doc_count in DOC_COUNTS:
        results[doc_count] = {}
        documents = generate_synthetic_docs(doc_count)

        for batch_size in BATCH_SIZES:
            # Skip batch sizes larger than doc count (they'd just be a single call)
            if batch_size > doc_count:
                continue

            latencies = []
            for iteration in range(ITERATIONS):
                run_count += 1
                try:
                    latency = await benchmark_single(query, documents, batch_size, api_key)
                    latencies.append(latency)
                    num_batches = (doc_count + batch_size - 1) // batch_size
                    print(
                        f"  [{run_count}/{total_runs}] docs={doc_count}, batch={batch_size}, "
                        f"batches={num_batches}, iter={iteration + 1}: {latency:.0f}ms"
                    )
                except Exception as e:
                    print(f"  [{run_count}/{total_runs}] FAILED: {e}")
                    latencies.append(float("nan"))

                # Small delay between runs to avoid burst throttling
                await asyncio.sleep(0.5)

            results[doc_count][batch_size] = latencies

        print()

    return results


def print_summary(results: dict):
    """Print a formatted summary table."""
    print("\n" + "=" * 80)
    print("BENCHMARK RESULTS SUMMARY")
    print("=" * 80)

    for doc_count in sorted(results.keys()):
        print(f"\n📊 Documents: {doc_count}")
        print(f"  {'Batch':>6} | {'Batches':>7} | {'Mean(ms)':>9} | {'Std(ms)':>8} | {'Min(ms)':>8} | {'Max(ms)':>8}")
        print(f"  {'-' * 6}-+-{'-' * 7}-+-{'-' * 9}-+-{'-' * 8}-+-{'-' * 8}-+-{'-' * 8}")

        best_mean = float("inf")
        best_batch = None

        for batch_size in sorted(results[doc_count].keys()):
            latencies = [l for l in results[doc_count][batch_size] if l == l]  # Filter NaN
            if not latencies:
                continue

            mean = statistics.mean(latencies)
            std = statistics.stdev(latencies) if len(latencies) > 1 else 0
            min_l = min(latencies)
            max_l = max(latencies)
            num_batches = (doc_count + batch_size - 1) // batch_size

            marker = ""
            if mean < best_mean:
                best_mean = mean
                best_batch = batch_size

            print(
                f"  {batch_size:>6} | {num_batches:>7} | {mean:>9.0f} | {std:>8.0f} | {min_l:>8.0f} | {max_l:>8.0f}"
            )

        if best_batch:
            print(f"  ✅ Best: batch_size={best_batch} ({best_mean:.0f}ms avg)")


def generate_plot(results: dict, output_path: str):
    """Generate matplotlib chart of results."""
    try:
        import matplotlib.pyplot as plt
        import matplotlib
        matplotlib.use("Agg")
    except ImportError:
        print("⚠️  matplotlib not installed. Skipping plot generation.")
        print("   Install with: pip install matplotlib")
        return

    fig, ax = plt.subplots(1, 1, figsize=(12, 7))

    colors = ["#2563eb", "#dc2626", "#16a34a"]
    markers = ["o", "s", "^"]

    for idx, doc_count in enumerate(sorted(results.keys())):
        batch_sizes_list = sorted(results[doc_count].keys())
        means = []
        stds = []

        for bs in batch_sizes_list:
            latencies = [l for l in results[doc_count][bs] if l == l]
            if latencies:
                means.append(statistics.mean(latencies))
                stds.append(statistics.stdev(latencies) if len(latencies) > 1 else 0)
            else:
                means.append(0)
                stds.append(0)

        ax.errorbar(
            batch_sizes_list,
            means,
            yerr=stds,
            label=f"{doc_count} documents",
            color=colors[idx % len(colors)],
            marker=markers[idx % len(markers)],
            linewidth=2.5,
            markersize=8,
            capsize=4,
            capthick=1.5,
        )

        # Mark the minimum point
        if means:
            min_idx = means.index(min(means))
            ax.annotate(
                f"{means[min_idx]:.0f}ms",
                xy=(batch_sizes_list[min_idx], means[min_idx]),
                xytext=(0, -20),
                textcoords="offset points",
                fontsize=9,
                fontweight="bold",
                color=colors[idx % len(colors)],
                ha="center",
            )

    ax.set_xlabel("Batch Size (docs per API call)", fontsize=12, fontweight="bold")
    ax.set_ylabel("Total Latency (ms)", fontsize=12, fontweight="bold")
    ax.set_title(
        f"DeepInfra Rerank Latency vs Batch Size\n"
        f"Model: {MODEL} | Max Concurrent: {MAX_CONCURRENT} | {ITERATIONS} iterations",
        fontsize=14,
        fontweight="bold",
    )
    ax.legend(fontsize=11, framealpha=0.9)
    ax.grid(True, alpha=0.3, linestyle="--")
    ax.set_xticks(BATCH_SIZES)

    # Add annotation about trade-off
    ax.text(
        0.98, 0.98,
        "Lower is better\nSmall batches = more parallelism but more HTTP overhead\nLarge batches = fewer calls but each takes longer",
        transform=ax.transAxes,
        fontsize=8,
        verticalalignment="top",
        horizontalalignment="right",
        style="italic",
        color="#666",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="wheat", alpha=0.5),
    )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    print(f"\n📈 Plot saved to: {output_path}")


async def main():
    output_dir = Path(__file__).parent
    output_dir.mkdir(parents=True, exist_ok=True)

    results = await run_benchmarks()

    # Save raw results
    json_path = output_dir / "benchmark_results.json"
    # Convert integer keys to strings for JSON
    json_results = {
        str(doc_count): {
            str(batch_size): latencies
            for batch_size, latencies in batch_data.items()
        }
        for doc_count, batch_data in results.items()
    }
    with open(json_path, "w") as f:
        json.dump(json_results, f, indent=2)
    print(f"\n💾 Raw results saved to: {json_path}")

    # Print summary
    print_summary(results)

    # Generate plot
    plot_path = output_dir / "benchmark_rerank_batch_size.png"
    generate_plot(results, str(plot_path))

    # Find overall best
    print("\n" + "=" * 80)
    print("RECOMMENDATION")
    print("=" * 80)
    all_configs = []
    for doc_count in results:
        for batch_size in results[doc_count]:
            latencies = [l for l in results[doc_count][batch_size] if l == l]
            if latencies:
                all_configs.append({
                    "doc_count": doc_count,
                    "batch_size": batch_size,
                    "mean_ms": statistics.mean(latencies),
                    "batches": (doc_count + batch_size - 1) // batch_size,
                })

    if all_configs:
        # For each doc_count, find the best batch_size
        for doc_count in sorted(results.keys()):
            configs_for_count = [c for c in all_configs if c["doc_count"] == doc_count]
            if configs_for_count:
                best = min(configs_for_count, key=lambda x: x["mean_ms"])
                print(
                    f"  {doc_count} docs → batch_size={best['batch_size']} "
                    f"({best['batches']} batches, {best['mean_ms']:.0f}ms avg)"
                )


if __name__ == "__main__":
    asyncio.run(main())
