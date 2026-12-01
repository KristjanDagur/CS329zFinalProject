"""Run the frozen serial timing panel after initializing both native workspaces."""
import concurrent.futures
import time

from intent_native import NativePool
import intent_probe as intent
import retrieval_probe as retrieval


class WarmNativePool(NativePool):
    def start(self):
        if self.started:
            return
        super().start()
        started = time.monotonic()

        def initialize(worker):
            session = self.request(worker, '/session', {'title': 'Workspace warmup'}, timeout=300)['id']
            self.request(worker, '/session/' + session, method='DELETE', timeout=15)

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.count) as pool:
            list(pool.map(initialize, self.workers))
        intent.dump(self.collector.base / 'live_warmup.json', {
            'workspaces': self.count,
            'wall_s': time.monotonic() - started,
            'model_calls': 0,
            'method': 'Create and delete an empty titled session in each workspace before timing.',
        })


if __name__ == '__main__':
    import sys

    retrieval.NativePool = WarmNativePool
    sys.argv[1:] = ['collect', '--split', 'live', '--workers', '1']
    retrieval.main()
