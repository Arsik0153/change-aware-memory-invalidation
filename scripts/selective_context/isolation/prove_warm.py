"""Exercise the real three-turn idle fence through native API and a synthetic SSE provider."""
from pathlib import Path

SOURCE = Path('/composition-source.py').read_text()
SOURCE = SOURCE.replace("    work=OUT/'workspace'\n    work.mkdir()", "    work=Path('/workspace')\n    work.mkdir(exist_ok=True)\n    (work/'src').mkdir()\n    (work/'src/querykit.py').write_text('def ready():\\n    return True\\n')")
start = SOURCE.index("        server.request('POST',f\"/api/session/{session['id']}/prompt\"")
end = SOURCE.index('    finally:\n        server.stop()', start)
replacement = '''        import importlib.util
        from types import SimpleNamespace
        spec=importlib.util.spec_from_file_location('warm_native_worker','/warm_worker.py')
        warm=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(warm)
        warm.OUT=OUT/'turn-evidence'
        warm.OUT.mkdir()
        Path('/state/evidence').mkdir(parents=True)
        os.environ['CAMI_CONTEXT_PROFILES']=str(OUT/'profiles')
        os.environ['CAMI_NATIVE_MODE']='incremental'
        manifest={'model_session_launches':0}
        turns=['Read fixture.py using the native read tool, then finish.',
               'Second turn: reply AUTHORED_DONE only.',
               'Third turn: reply AUTHORED_DONE only.']
        warm.warm_turns(server,session,SimpleNamespace(message_page_size=100),manifest,{'prompt':json.dumps({'turns':turns})})
        receipts=json.loads((warm.OUT/'warm-sequence.json').read_text())
        assert receipts['all_turns_succeeded'] and manifest['model_session_launches']==3
        assert all(r['new_idle_fence'] for r in receipts['turns'])
        assert [r['assistant_count'] for r in receipts['turns']]==[2,3,4]
        audits=[json.loads(line) for line in Path('/state/evidence/context-projection.jsonl').read_text().splitlines()]
        (OUT/'projection.json').write_text(json.dumps(audits,indent=2))
        assert len(audits)==4 and all(a['status']=='projected' for a in audits), [(a['status'],a.get('error')) for a in audits]
        assert len(requests)==4
        assert all((warm.OUT/'turns'/str(i)/'querykit.source.txt').is_file() for i in range(1,4))
        (OUT/'result.json').write_text(json.dumps({'passed':True,'real_model_calls':0,
            'real_credentials_read':False,'native_turns':3,'native_provider_requests_to_authored_stub':4,
            'new_idle_fences':True,'full_audit_coverage':True,'source_checkpoints':3},indent=2))
'''
SOURCE = SOURCE[:start]+replacement+SOURCE[end:]
exec(compile(SOURCE,'authored-warm-composition','exec'))
