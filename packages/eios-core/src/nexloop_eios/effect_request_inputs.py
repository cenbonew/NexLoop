"""ADR-049. Owned by one guarded effect transaction, never by a pool or Run."""

from collections import Counter
from datetime import UTC, datetime, timedelta
import json
import os

from nexloop_eios import effect_profile


class RequestInputs:
    def __init__(self):
        self.definitions = {}
        self.proofs = {}
        self.used = Counter()
        self.counts = {}
        self.individual_failed = False

    @classmethod
    def configured(cls):
        run = os.environ.get('NEXLOOP_EFFECT_RUN_INPUT_REUSE') == '1'
        return cls() if run else None

    def count(self, item, event, n=1):
        self.counts.setdefault(item, Counter())[event] += n
        profile = effect_profile._active.get()
        if profile is not None:
            profile.reuse = self.counts

    def report(self):
        if self.counts and effect_profile._active.get() is None:
            try:
                effect_profile._log.warning('effect_reuse_counts %s', json.dumps({'reuse': self.counts, 'stages': {}}))
            except Exception:
                pass  # Diagnostics cannot change a committed result.

    def hit(self, item):
        self.used[item] += 1
        self.count(item, 'reuse_hits')

    def run_input(self, target):
        try:
            proof = self.proofs[target]
            if datetime.fromisoformat(proof['expires_at']) - datetime.now(UTC) < timedelta(seconds=5):
                self.count('run_proof', 'short_lifetime_rebuilds')
                return None
            return self.definitions[target], proof
        except Exception:
            self.count('run_proof', 'reuse_misses')
            self.count('run_proof', 'fallback_targets')
            return None

    def final_proofs(self, port, run):
        from nexloop_eios.action_definitions import PostgresActionDefinitionReader

        reader = None
        proofs = []
        for target in sorted(run.run_context.allowed_resources):
            pair = self.run_input(target)
            if pair is None:
                if reader is None:
                    reader = self.individual_input(PostgresActionDefinitionReader, port.pool, run, port.signer)
                pair = self.individual_input(port._build_run_input, reader, run, target)
            else:
                self.hit('run_proof')
            proofs.append(pair[1])
        return proofs

    def individual_input(self, build, *args, **kwargs):
        try:
            return build(*args, **kwargs)
        except Exception:
            self.individual_failed = True
            raise

    def attempt(self, db, optimized, individual):
        """A failed statement must be rolled back before the individual SQL check."""
        from nexloop_eios.effect_intents import EffectIntentConflict, EffectIntentUnavailable
        from nexloop_eios.service_offerings import CatalogScopeDenied
        import psycopg

        self.used.clear()
        self.individual_failed = False
        finished = False
        try:
            with db.transaction():
                result = optimized()
                finished = True
            return result
        except EffectIntentConflict:
            raise
        except Exception as error:
            state = getattr(error, 'sqlstate', None)
            if isinstance(error, EffectIntentUnavailable):
                state = (error.diagnosis or {}).get('sqlstate')
            driver_error = error.__cause__ or error.__context__
            if isinstance(driver_error, psycopg.OperationalError):
                raise
            refusal = state in ('42501', '22023') or isinstance(error, CatalogScopeDenied)
            if finished or self.individual_failed or not self.used or (state and not refusal) or isinstance(error, psycopg.OperationalError):
                raise
            items = self.used.copy()
            for item, n in items.items():
                self.count(item, 'fallback_targets', n)
                if refusal:
                    self.count(item, 'reuse_refused_then_rebuilt', n)
        result = individual()
        if refusal:
            for item, n in items.items():
                self.count(item, 'rebuilt_allowed', n)
        return result
