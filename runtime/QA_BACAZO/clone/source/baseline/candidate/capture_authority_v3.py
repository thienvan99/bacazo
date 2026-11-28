"""V3 local, human-reviewed capture authorization. Not a signature or QA generator.
The decision record is supplied on the designated machine, outside the source ZIP.
No network, DB writes, trusted timestamp or official admission here.
"""
import hashlib, json, platform, re, threading
from pathlib import Path
from vendor.openfootball_adapter import unique_object, bad_constant

ROOT = Path(__file__).resolve().parents[2]
POLICY = 'OWNER-V1-20261115-KD258-C-AUTO-01'
RECORD = 'BACAZO_CAPTURE_DECISION.json'
MANIFEST = 'MANIFEST_V3_CAPTURE.json'
COMBINED_C2_DECISION_ID = 'OWNER-C2-COMBINED-19-20261118'
HEX = re.compile(r'[a-f0-9]{64}\Z')
# Receipt is a local administrative record; it is not cryptographic authentication.
# Code cannot attest to ACL, retention, source rights or identity of QA on its own.

def _sha(raw): return hashlib.sha256(raw).hexdigest()

def _read(path,limit):
    if path.is_symlink() or not path.is_file(): raise ValueError('missing/linked evidence')
    with path.open('rb') as f: raw=f.read(limit+1)
    if not 0<len(raw)<=limit: raise ValueError('evidence length')
    return raw

def _json(raw): return json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object,parse_constant=bad_constant)

def _check(ok):
    if not ok: raise ValueError('capture decision mismatch')

def check_authority(root=ROOT, *, return_binding=False):
    """Return approved mode, or deny. The attestation binds code, target and scope.
    Missing, changed or withdrawn decision denies subsequent GET and projection.
    Only an actual external evaluator/target operator may create these records.
    """
    try:
        root=Path(root).resolve(strict=True)
        record_raw=_read(root/RECORD,32*1024)
        d=_json(record_raw)
        _check(type(d) is dict and set(d)=={'policy','scope','mode','host','root','manifest_sha256','evidence_sha256','decision_id'})
        _check(d['policy']==POLICY and d['scope']=='RAM_CAPTURE_VIEW_ONLY' and d['mode'] in ('CONTROLLED_PROBE','PERIODIC_T2'))
        _check(d['host']==platform.node() and d['root']==str(root) and platform.system()=='Windows')
        _check(type(d['decision_id']) is str and d['decision_id']==COMBINED_C2_DECISION_ID)
        _check(all(type(d[k]) is str and HEX.fullmatch(d[k]) for k in ('manifest_sha256','evidence_sha256')))
        evidence=_read(root/'BACAZO_CAPTURE_EVIDENCE.md',128*1024)
        _check(_sha(evidence)==d['evidence_sha256'])
        evidence_text=evidence.decode('utf-8')
        owner_c_sha=_sha(_read(root/'OWNER_C.md',128*1024))
        sportmonks_addendum=_sha(_read(root/'OWNER_C2_SPORTMONKS.md',128*1024))
        sportstatsapi_addendum=_sha(_read(root/'OWNER_C2_SPORTSTATSAPI.md',128*1024))
        _check(f"OWNER_C.md SHA-256: {owner_c_sha}" in evidence_text)
        _check(f"OWNER_C2_SPORTMONKS.md SHA-256: {sportmonks_addendum}" in evidence_text)
        _check(f"OWNER_C2_SPORTSTATSAPI.md SHA-256: {sportstatsapi_addendum}" in evidence_text)
        manifest=_read(root/MANIFEST,512*1024)
        _check(_sha(manifest)==d['manifest_sha256'])
        # All distributed source files, including gate and model, must match.
        m=_json(manifest); _check(type(m) is dict and bool(m))
        required={'app38.py','automatic_update37.py','capture_view37.py','baseline/candidate/capture_authority_v3.py','baseline/candidate/transport_plan.py','baseline/candidate/https_capture.py','baseline/vendor/openfootball_adapter.py','baseline/vendor/openfootball_result_gateway.py','baseline/candidate/open_matchday_adapter.py','baseline/candidate/source_ingress.py','data/open_matchday_source_config.json','owner_live_view.py','web/assets/app.js','web/assets/engine.js','baseline/vendor/engine.js','web/model/parameters.json','baseline/m0b_binding.js','OWNER_V3.md','OWNER_C.md','B63_PROVIDER_REVIEW_GATE.md','OPENFOOTBALL_RESULT_GATE.md','daily_review_cycle.py','tests/test_openfootball_result_gateway.py','tests/test_daily_review_cycle.py'}
        required |= {
            'baseline/candidate/sportmonks_adapter.py',
            'baseline/candidate/sportmonks_transport.py',
            'data/sportmonks_source_config.json',
            'OWNER_C2_SPORTMONKS.md',
            'run_sportmonks_probe.py',
            'prepare_sportmonks_owner_records.py',
            'baseline/candidate/sportstatsapi_adapter.py',
            'baseline/candidate/sportstatsapi_transport.py',
            'data/sportstatsapi_source_config.json',
            'data/sportstatsapi_target_leagues.json',
            'OWNER_C2_SPORTSTATSAPI.md',
            'run_sportstatsapi_probe.py',
            'prepare_c2_provider_owner_records.py',
            'tests/test_sportstatsapi_adapter.py',
            'tests/test_sportstatsapi_transport.py',
            'CODEX_PC_C2_SPORTSTATSAPI.md',
            'SPORTSTATSAPI_C2_REPORT.md',
            'SPORTSTATSAPI_C2_TEST_LOG.txt',
            'baseline/candidate/result_collection.py',
            'baseline/candidate/result_capture.py',
            'run_kq4_results_collector.py',
            'tests/test_result_collection.py',
            'tests/test_result_capture.py',
            'KQ4_RESULT_COLLECTOR_REPORT.md',
        }
        _check(required<=set(m))
        for rel,v in m.items():
            p=root/rel
            _check(type(rel) is str and '\\' not in rel and not Path(rel).is_absolute() and '..' not in Path(rel).parts and p.resolve().is_relative_to(root) and not any(x.is_symlink() for x in (p,*[a for a in p.parents if a!=root and root in a.parents])))
            _check(p.is_file() and type(v) is dict and set(v)=={'size','sha256'} and type(v['size']) is int and 0<=v['size']<=16*1024*1024 and type(v['sha256']) is str and HEX.fullmatch(v['sha256']))
            with p.open('rb') as f: b=f.read(v['size']+1)
            _check(len(b)==v['size'] and _sha(b)==v['sha256'])
        return (d['mode'], _sha(record_raw)) if return_binding else d['mode']
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,OverflowError) as exc:
        raise PermissionError('V3_CAPTURE_EVIDENCE_MISSING_OR_INVALID') from exc


# Scope binding is process-local. Revocation or a different record after activation
# requires a fresh authorized session; never re-expose a batch from an old grant.
_lock=threading.Lock()
_binding=None
_revoked=False
_owner_view=False
_owner_policy=None

def _check_stop():
    """Called under _lock. A stop marker can only deny, never grant rights."""
    global _revoked
    try:
        (ROOT/'BACAZO_CAPTURE_STOP').lstat()
    except FileNotFoundError:
        pass
    except OSError:
        _revoked=True
    else:
        _revoked=True
    if _revoked: raise PermissionError('V3_CAPTURE_SESSION_REVOKED')

def _check_owner_policy():
    """Detect local policy withdrawal/change, not attest source/target rights."""
    global _owner_policy, _revoked
    try:
        current=tuple(_sha(_read(ROOT/name,128*1024)) for name in ('OWNER_C.md','OWNER_V3.md'))
        if _owner_policy is not None and current!=_owner_policy:
            raise ValueError('policy changed')
    except (OSError,ValueError):
        _revoked=True
        raise PermissionError('V3_CAPTURE_OWNER_POLICY_CHANGED') from None
    _owner_policy=current

def revoke_session():
    """Process-local stop for reviewed revocation/source changes; no regrant."""
    global _revoked
    with _lock:
        _revoked=True

def enable_owner_view():
    """Used only by the new explicit local read-only launcher; no admission."""
    global _owner_view, _revoked
    with _lock:
        _check_stop()
        if _binding is not None:
            _revoked=True
            raise PermissionError('V3_CAPTURE_SESSION_CHANGED')
        _check_owner_policy()
        _owner_view=True


def require_session():
    global _binding, _revoked
    with _lock:
        _check_stop()
        if _owner_view:
            _check_owner_policy()
            return 'OWNER_AUTO_VIEW'
        try:
            binding=check_authority(return_binding=True)
        except PermissionError:
            if _binding is not None: _revoked=True
            raise
        if _binding is None: _binding=binding
        elif binding!=_binding:
            _revoked=True
            raise PermissionError('V3_CAPTURE_SESSION_CHANGED')
        return binding[0]
