"""Rerun v4 runs that never started because of an infrastructure fault, once, under a new run ID.

Frozen failure policy (verified_protocol_v4.json): runs that never complete because of infrastructure
faults are recorded and rerun once under a new run ID. On December 9, 2026 the Mac lost network access
while the six lanes ran; Docker Hub pulls failed with "no such host", and 468 runs ended as
<run_id>.batch-error.json with no run directory. This driver finds every v4 run ID that has a
batch-error file and no result, and runs the same (task, model set, condition) as
'v4b-...' with the unchanged verified_probe_v4.run(). The original error files stay in place.

    VERIFIED_PROTOCOL=verified_protocol_v4.json uv run --no-project --python 3.12 \
        python verified_v4_rerun.py --lane N --delete-workspace --remove-images
"""
import argparse
import json
import time

import verified_probe_v4 as v4

PREFIX, RERUN = v4.PROTOCOL['run_prefix'], v4.PROTOCOL['run_prefix'] + 'b'


def pending(lane):
    out = []
    for iid in v4.lane_tasks(lane):
        for ms, mode, condition, rollout in v4.task_plan(iid, list(v4.PROTOCOL['model_sets']), v4.PROTOCOL['writer_modes'],
                                                         v4.PROTOCOL['conditions'], v4.PROTOCOL['rollouts']):
            first = v4.run_id_for(PREFIX, iid, ms, mode, condition, rollout)
            if (v4.RUNS / f'{first}.batch-error.json').exists() and not (v4.RUNS / first / 'result.json').exists():
                out.append((iid, ms, mode, condition, rollout))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lane', type=int, required=True)
    parser.add_argument('--delete-workspace', action='store_true')
    parser.add_argument('--remove-images', action='store_true')
    parser.add_argument('--opencode', default=str(v4.ROOT / '.runtime/opencode'))
    args = parser.parse_args()
    rows, plan = v4.tasks(), pending(args.lane)
    print(f'lane {args.lane}: {len(plan)} reruns', flush=True)
    for n, (iid, ms, mode, condition, rollout) in enumerate(plan, 1):
        run_id = v4.run_id_for(RERUN, iid, ms, mode, condition, rollout)
        if (v4.RUNS / run_id).exists():
            print(f'[{n}/{len(plan)}] {run_id}: exists; skipped', flush=True)
        else:
            started = time.monotonic()
            try:
                r = v4.run(argparse.Namespace(task=iid, condition=condition, run_id=run_id, opencode=args.opencode,
                                              delete_workspace=args.delete_workspace, mode=mode, model_set=ms,
                                              rollout=rollout, lane=args.lane, quiet=True))
                print(f"[{n}/{len(plan)}] {run_id}: passed={r['passed']} cost=${r['accounted_cost_usd']:.4f}", flush=True)
            except Exception as error:
                v4.dump(v4.RUNS / f'{run_id}.batch-error.json', {'error_type': type(error).__name__, 'message': str(error)[:1000],
                                                                 'elapsed_s': time.monotonic() - started})
                print(f'[{n}/{len(plan)}] {run_id}: ERROR {type(error).__name__}: {str(error)[:200]}', flush=True)
                if 'budget' in str(error).lower():
                    break
        last_of_task = n == len(plan) or plan[n][0] != iid
        if args.remove_images and last_of_task:
            v4.docker('image', 'rm', rows[iid]['image'], check=False)


if __name__ == '__main__':
    main()
