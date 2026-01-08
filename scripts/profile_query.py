#!/usr/bin/env python3
"""
Standalone LightRAG Search Profiler

This script profiles the LightRAG search pipeline without requiring
the full backend setup. It works directly with LightRAG's core.

Usage:
    # From the LightRAG directory
    cd LightRAG
    python scripts/profile_query.py --query "your query" --mode mix

    # With flamegraph
    pip install py-spy
    sudo python scripts/profile_query.py --flamegraph

Requirements:
    pip install py-spy viztracer memory_profiler
"""

import argparse
import asyncio
import cProfile
import io
import json
import pstats
import sys
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List

# Add LightRAG to path
LIGHTRAG_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(LIGHTRAG_ROOT))


@dataclass
class StageTimer:
    """Timer for measuring stage durations."""

    timings: Dict[str, List[float]] = field(default_factory=lambda: defaultdict(list))
    _current_starts: Dict[str, float] = field(default_factory=dict)

    def start(self, name: str):
        self._current_starts[name] = time.perf_counter()

    def stop(self, name: str) -> float:
        if name not in self._current_starts:
            return 0.0
        duration = (time.perf_counter() - self._current_starts.pop(name)) * 1000
        self.timings[name].append(duration)
        return duration

    @asynccontextmanager
    async def time(self, name: str):
        self.start(name)
        try:
            yield
        finally:
            self.stop(name)

    def get_stats(self) -> Dict[str, Dict[str, float]]:
        import statistics

        result = {}
        for name, times in self.timings.items():
            if not times:
                continue
            result[name] = {
                "avg_ms": round(statistics.mean(times), 2),
                "min_ms": round(min(times), 2),
                "max_ms": round(max(times), 2),
                "std_ms": round(statistics.stdev(times), 2) if len(times) > 1 else 0,
                "count": len(times),
            }
        return result

    def print_report(self):
        stats = self.get_stats()

        print("\n" + "=" * 70)
        print("LIGHTRAG QUERY PROFILING RESULTS")
        print("=" * 70)

        if not stats:
            print("No timing data collected.")
            return

        # Sort by avg time descending
        sorted_stages = sorted(
            stats.items(), key=lambda x: x[1]["avg_ms"], reverse=True
        )

        print(f"\n{'Stage':<35} {'Avg (ms)':<12} {'Std':<10} {'Count':<8}")
        print("-" * 65)

        for name, s in sorted_stages:
            print(
                f"{name:<35} {s['avg_ms']:<12.2f} {s['std_ms']:<10.2f} {s['count']:<8}"
            )

        # Identify bottlenecks
        total_time = stats.get("total_query", {}).get("avg_ms", 0)
        if total_time > 0:
            print("\n🔥 BOTTLENECK ANALYSIS:")
            for name, s in sorted_stages[:5]:
                if name != "total_query":
                    pct = s["avg_ms"] / total_time * 100
                    print(f"   • {name}: {s['avg_ms']:.2f}ms ({pct:.1f}%)")

        print("=" * 70)


# Global timer
timer = StageTimer()


async def profile_lightrag_query(
    working_dir: str,
    query: str,
    mode: str = "mix",
    top_k: int = 20,
    iterations: int = 5,
    warmup: int = 2,
) -> Dict[str, Any]:
    """
    Profile LightRAG query operations.
    """
    from lightrag import LightRAG, QueryParam

    print("\n" + "=" * 70)
    print("🔬 LIGHTRAG QUERY PROFILING")
    print("=" * 70)
    print(f"\nWorking dir: {working_dir}")
    print(f"Query: {query[:50]}...")
    print(f"Mode: {mode}")
    print(f"Iterations: {iterations} (+ {warmup} warmup)")

    # Initialize LightRAG
    print("\n📦 Initializing LightRAG...")
    async with timer.time("lightrag_init"):
        rag = LightRAG(working_dir=working_dir)

    # Create query params
    param = QueryParam(
        mode=mode,
        top_k=top_k,
        only_need_context=True,  # Skip LLM generation for profiling
    )

    # Warmup
    print(f"\n🔥 Running {warmup} warmup iterations...")
    for i in range(warmup):
        await rag.aquery(query, param)
        print(f"   Warmup {i + 1}/{warmup} complete")

    # Profiled runs
    print(f"\n📊 Running {iterations} profiled iterations...")
    results = []

    for i in range(iterations):
        async with timer.time("total_query"):
            result = await rag.aquery(query, param)
            results.append(result)

        total_time = timer.timings["total_query"][-1]
        print(f"   Iteration {i + 1}/{iterations}: {total_time:.2f}ms")

    timer.print_report()

    return {
        "stats": timer.get_stats(),
        "iterations": iterations,
        "mode": mode,
    }


async def deep_profile_query(
    working_dir: str,
    query: str,
    mode: str = "mix",
    top_k: int = 20,
) -> Dict[str, Any]:
    """
    Deep profile with internal function instrumentation.
    """
    from lightrag import LightRAG, QueryParam
    from lightrag.operations import query as query_module

    print("\n" + "=" * 70)
    print("🔬 DEEP PROFILING WITH INSTRUMENTATION")
    print("=" * 70)

    # List of functions to instrument
    functions_to_profile = [
        "kg_query",
        "naive_query",
        "extract_keywords_only",
        "get_keywords_from_query",
        "_perform_kg_search",
        "_get_node_data",
        "_get_edge_data",
        "_get_vector_context",
        "_apply_token_truncation",
        "_merge_all_chunks",
        "_build_context_str",
        "_build_query_context",
    ]

    original_funcs = {}

    def make_wrapper(name: str, func: Callable):
        async def wrapper(*args, **kwargs):
            async with timer.time(name):
                return await func(*args, **kwargs)

        return wrapper

    # Patch functions
    for func_name in functions_to_profile:
        if hasattr(query_module, func_name):
            original = getattr(query_module, func_name)
            original_funcs[func_name] = original
            setattr(query_module, func_name, make_wrapper(func_name, original))

    try:
        rag = LightRAG(working_dir=working_dir)
        param = QueryParam(mode=mode, top_k=top_k, only_need_context=True)

        # Warmup
        print("\n🔥 Warming up...")
        await rag.aquery(query, param)
        timer.timings.clear()  # Reset after warmup

        # Profile
        print("\n📊 Running deep profile...")
        async with timer.time("total_query"):
            result = await rag.aquery(query, param)

        timer.print_report()

        return {"stats": timer.get_stats()}

    finally:
        # Restore original functions
        for func_name, original in original_funcs.items():
            setattr(query_module, func_name, original)


def run_cprofile(
    working_dir: str,
    query: str,
    mode: str = "mix",
    iterations: int = 5,
    output_path: str = "lightrag_profile.prof",
):
    """
    Run cProfile analysis on LightRAG queries.
    """
    from lightrag import LightRAG, QueryParam

    print("\n📊 Running cProfile analysis...")

    profiler = cProfile.Profile()

    async def run_queries():
        rag = LightRAG(working_dir=working_dir)
        param = QueryParam(mode=mode, only_need_context=True)

        for _ in range(iterations):
            await rag.aquery(query, param)

    profiler.enable()
    asyncio.run(run_queries())
    profiler.disable()

    # Save stats
    profiler.dump_stats(output_path)

    # Print summary
    s = io.StringIO()
    stats = pstats.Stats(profiler, stream=s)
    stats.sort_stats("cumulative")
    stats.print_stats(30)

    print(s.getvalue())
    print(f"\n✅ Profile saved to: {output_path}")
    print(f"   View with: snakeviz {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Profile LightRAG search performance",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "-d",
        "--working-dir",
        default="./test_workdir",
        help="LightRAG working directory with indexed data",
    )
    parser.add_argument(
        "-q",
        "--query",
        default="What are the main topics and themes?",
        help="Query to profile",
    )
    parser.add_argument(
        "-m",
        "--mode",
        default="mix",
        choices=["naive", "local", "global", "hybrid", "mix"],
        help="Search mode",
    )
    parser.add_argument(
        "-i",
        "--iterations",
        type=int,
        default=5,
        help="Number of profiling iterations",
    )
    parser.add_argument(
        "-w",
        "--warmup",
        type=int,
        default=2,
        help="Number of warmup iterations",
    )
    parser.add_argument(
        "--deep",
        action="store_true",
        help="Run deep profiling with function instrumentation",
    )
    parser.add_argument(
        "--cprofile",
        action="store_true",
        help="Run cProfile analysis",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="profile_output",
        help="Output directory",
    )

    args = parser.parse_args()

    # Create output directory
    output_dir = Path(args.output)
    output_dir.mkdir(exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if args.cprofile:
        run_cprofile(
            working_dir=args.working_dir,
            query=args.query,
            mode=args.mode,
            iterations=args.iterations,
            output_path=str(output_dir / f"cprofile_{timestamp}.prof"),
        )
    elif args.deep:
        result = asyncio.run(
            deep_profile_query(
                working_dir=args.working_dir,
                query=args.query,
                mode=args.mode,
            )
        )

        output_file = output_dir / f"deep_profile_{timestamp}.json"
        with open(output_file, "w") as f:
            json.dump(result, f, indent=2)
        print(f"\n✅ Results saved to: {output_file}")
    else:
        result = asyncio.run(
            profile_lightrag_query(
                working_dir=args.working_dir,
                query=args.query,
                mode=args.mode,
                iterations=args.iterations,
                warmup=args.warmup,
            )
        )

        output_file = output_dir / f"timing_{timestamp}.json"
        with open(output_file, "w") as f:
            json.dump(result, f, indent=2)
        print(f"\n✅ Results saved to: {output_file}")


if __name__ == "__main__":
    main()
