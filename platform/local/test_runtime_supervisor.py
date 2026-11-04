"""Process-recovery policy tests. No local services are terminated by these tests."""
import importlib.util
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('runtime_supervisor', Path(__file__).with_name('runtime_supervisor.py'))
supervisor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supervisor)


class RecoveryPolicyTest(unittest.TestCase):
    def allowed(self, **patch):
        inputs = dict(alive=False, healthy=False, port_occupied=False, uncertain=False, attempts=[], now=1000)
        inputs.update(patch)
        return supervisor.restart_allowed(**inputs)

    def test_absent_service_can_recover(self):
        self.assertTrue(self.allowed())

    def test_unhealthy_live_process_is_not_restarted(self):
        self.assertFalse(self.allowed(alive=True))

    def test_occupied_port_and_unknown_owner_are_preserved(self):
        self.assertFalse(self.allowed(port_occupied=True))
        self.assertFalse(self.allowed(uncertain=True))
        self.assertFalse(self.allowed(healthy=True))

    def test_restart_budget_is_bounded_but_recovers_after_window(self):
        self.assertFalse(self.allowed(attempts=[500, 600, 900]))
        self.assertTrue(self.allowed(attempts=[100, 200, 900]))

    def test_pid_reuse_or_changed_command_is_not_same_process(self):
        command = [str(supervisor.RUNTIME / 'venv/Scripts/python.exe'), '-m', 'uvicorn', 'uap_worker.app:app']
        saved = {'command': command, 'creationDate': 'original'}
        actual = {'CommandLine': ' '.join(command), 'CreationDate': 'original'}
        self.assertTrue(supervisor.process_matches(saved, actual))
        self.assertFalse(supervisor.process_matches(saved, {**actual, 'CreationDate': 'reused'}))
        self.assertFalse(supervisor.process_matches(saved, {**actual, 'CommandLine': 'unrelated.exe'}))


class IntentionalStopTest(unittest.TestCase):
    def setUp(self):
        self.launcher = supervisor.load_launcher()
        self.workspace = TemporaryDirectory(prefix='supervisor-policy-', dir=supervisor.RUNTIME / 'test-temp')
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.control = self.root / 'runtime/service-supervisor'
        self.control.mkdir(parents=True)
        self.owner = {'pid': 123, 'creationDate': 'owned'}
        (self.control / 'owner.json').write_text(supervisor.json.dumps(self.owner), encoding='utf-8')
        self.launcher.RUNTIME = self.root

    def test_manual_service_stop_first_stops_monitoring(self):
        info = {'CommandLine': str(self.launcher.SOURCE / 'local/runtime_supervisor.py') + ' run', 'CreationDate': 'owned'}
        with patch.object(self.launcher, 'process_info', side_effect=[info, None, None]):
            self.launcher.stop_supervisor()
        self.assertTrue((self.control / 'stop.request').is_file())

    def test_reused_owner_pid_prevents_service_stop(self):
        with patch.object(self.launcher, 'process_info', return_value={'CommandLine': 'unrelated.exe', 'CreationDate': 'other'}):
            with self.assertRaises(RuntimeError):
                self.launcher.stop_supervisor()
        self.assertFalse((self.control / 'stop.request').exists())

    def test_no_monitor_does_not_block_existing_stop_command(self):
        with patch.object(self.launcher, 'process_info', return_value=None):
            self.launcher.stop_supervisor()
        self.assertFalse((self.control / 'stop.request').exists())


if __name__ == '__main__':
    unittest.main()
