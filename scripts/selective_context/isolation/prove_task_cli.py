"""Offline installed native task CLI proof against an owned service and synthetic provider."""
from pathlib import Path

SOURCE=Path('/composition-source.py').read_text()
SOURCE=SOURCE.replace("    subprocess.run(['git', 'init', '-q', str(work)], check=True)","""    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    subprocess.run(['git','-C',str(work),'add','.'],check=True)
    subprocess.run(['git','-C',str(work),'-c','user.name=Authored','-c','user.email=authored@example.invalid','commit','-qm','Initial source only'],check=True)""")
SOURCE=SOURCE.replace('    server=PrivateServer(environment,work,private)', '''    from unittest.mock import patch
    cli_home=Path('/tmp/authored-task-cli-home')
    (cli_home/'.config/opencode').mkdir(parents=True)
    environment['HOME']=str(cli_home)
    environment['OPENCODE_CONFIG_DIR']=str(config.parent)
    environment['OPENCODE_CONFIG']=str(config)
    raw_popen=subprocess.Popen
    def launch_service(argv,**options):
        assert argv[0]==str(BINARY) and argv[1]=='serve'
        return raw_popen([*argv,'--service'],**options)
    with patch('subprocess.Popen',launch_service):
        server=PrivateServer(environment,work,private)
    def wait_owned_service():
        from cami.opencode.run_task import service_url
        deadline=time.monotonic()+20
        original_password=server.password
        while time.monotonic()<deadline:
            try:
                server.url=service_url()
                candidates=[(original_password,'authored process environment')]
                for home in [Path('/tmp/authored-composition'),cli_home]:
                    for info_file in home.rglob('service.json'):
                        if info_file.is_symlink() or info_file.stat().st_size>4096:
                            continue
                        value=json.loads(info_file.read_text()).get('password')
                        if isinstance(value,str):
                            candidates.append((value,str(info_file)))
                for password,origin in candidates:
                    server.password=password
                    try:
                        server.request('GET','/api/info',timeout=1)
                    except Exception:
                        continue
                    (cli_home/'.config/opencode/service.json').write_text(json.dumps({'password':password}))
                    (OUT/'service-readiness.json').write_text(json.dumps({'url':server.url,'password_source':origin,'managed_service_flag':True}))
                    return
            except Exception:
                pass
            time.sleep(.1)
        raise TimeoutError('Owned managed-service discovery/auth readiness')
''')
SOURCE=SOURCE.replace('        server.wait_ready()','        wait_owned_service()')
start=SOURCE.index("        session=server.request('POST','/api/session'")
end=SOURCE.index('    finally:\n        server.stop()',start)
SOURCE=SOURCE[:start]+'''        import hashlib
        import urllib.parse
        if os.environ.get('CAMI_CLI_CONFIG_PROBE')=='1':
            plugin_observations={}
            for label,query in [('flat',{'directory':str(work)}),('location',{'location[directory]':str(work)})]:
                observed=server.request('GET','/api/plugin?'+urllib.parse.urlencode(query))['data']
                plugin_observations[label]=[{k:p.get(k) for k in ['id','state']} for p in observed]
            (OUT/'plugin-admission.json').write_text(json.dumps(plugin_observations,indent=2))
            observed_config=server.request('GET','/api/config?'+urllib.parse.urlencode({'location[directory]':str(work)}))
            server.request('GET','/api/agent?'+urllib.parse.urlencode({'location[directory]':str(work)}))
            after_agents=server.request('GET','/api/plugin?'+urllib.parse.urlencode({'location[directory]':str(work)}))['data']
            (OUT/'configuration-premise.json').write_text(json.dumps({
                'premise':'Managed serve --service reads the same explicitly provided opencode.json as ordinary serve.',
                'written_config_path':str(config),'written_config_sha256':hashlib.sha256(config.read_bytes()).hexdigest(),
                'observed_config':observed_config,'plugin_observations':plugin_observations,
                'plugins_after_agent_catalog':[{k:p.get(k) for k in ['id','state']} for p in after_agents],
                'real_model_calls':0},indent=2))
            (OUT/'result.json').write_text(json.dumps({'configuration_probe_completed':True,'real_model_calls':0,'real_credentials_read':False},indent=2))
            return
        (OUT/'profiles').mkdir()
        task='Read fixture.py using the native read tool, then finish.'
        (OUT/'task.txt').write_text(task)
        (OUT/'external.json').write_text(json.dumps({'config_sha256':hashlib.sha256(config.read_bytes()).hexdigest(),
             'provider':'owned authored SSE only','binary_sha256':EXPECTED_BINARY_SHA}))
        expected=hashlib.sha256(SOURCE.encode()).hexdigest()
        grade=[sys.executable,'-I','-B','-c',
               "import hashlib,pathlib;assert hashlib.sha256(pathlib.Path('fixture.py').read_bytes()).hexdigest()=="+repr(expected)]
        command=[sys.executable,'-I','-B','-m','cami.opencode.run_task','--mode','native',
                 '--native-profiles',str(OUT/'profiles'),'--workspace',str(work),
                 '--memory-root',str(OUT/'task-memory'),'--journal-root',str(OUT/'journals'),
                 '--task-file',str(OUT/'task.txt'),'--context-file',str(OUT/'external.json'),
                 '--opencode-binary',str(BINARY),'--grade-json',json.dumps(grade)]
        cli_env={**environment,'HOME':str(cli_home),'PYTHONDONTWRITEBYTECODE':'1'}
        result=subprocess.run(command,cwd=work,env=cli_env,capture_output=True,text=True,timeout=90)
        from container_common import redact_string
        (OUT/'cli.stdout.txt').write_text(redact_string(result.stdout,{server.password}))
        (OUT/'cli.stderr.txt').write_text(redact_string(result.stderr,{server.password}))
        assert result.returncode==0, 'installed native CLI failed; see sanitized diagnostics'
        terminal=json.loads(result.stdout)
        assert terminal['execution']=='success' and terminal['quality']=='pass'
        assert not terminal.get('replayed') and not terminal.get('cache_recorded')
        journal=Path(terminal['journal'])
        audits=[json.loads(line) for line in (journal/'native-context.jsonl').read_text().splitlines()]
        assert len(audits)==len(requests)==2 and all(a['status']=='projected' for a in audits)
        assert [a['requestSequence'] for a in audits]==[1,2]
        outputs=[x for x in requests[1]['input'] if x.get('type')=='function_call_output']
        assert outputs[0]['call_id']=='call_fixture_read'
        assert '[CAMI repeated fixture.py:1-2;' in outputs[0]['output']
        assert json.dumps(requests[1]['input']).count('NATIVE_CONTEXT_SENTINEL_')==40
        assert terminal['telemetry']['complete'] and terminal['telemetry']['requests']==2
        (OUT/'result.json').write_text(json.dumps({'passed':True,'real_model_calls':0,
            'real_credentials_read':False,'installed_native_task_cli':True,'quality':'pass',
            'execution':'success','ordinary_forwarded_requests':2,'complete_native_audits':True,
            'journal_and_terminal_usage_complete':True,'exact_replay':False,'solution_cache_recorded':False,
            'source_only_projection_in_actual_wire':True},indent=2))
'''+SOURCE[end:]
exec(compile(SOURCE,'authored-native-task-cli','exec'))
