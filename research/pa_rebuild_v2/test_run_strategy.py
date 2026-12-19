"""Exercise the offline command on synthetic Parquet without application fixtures."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import pandas as pd

HERE = Path(__file__).resolve().parent

class CommandTests(unittest.TestCase):
    def test_parquet_to_auditable_output_and_no_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="cli_test_", dir=HERE) as tmp:
            root=Path(tmp)
            t=pd.date_range("2024-01-01", periods=100, freq="15min", tz="UTC")
            data=pd.DataFrame({"ts":t.as_unit("ms").asi8, "open":100., "high":101., "low":99., "close":[100.+(.1 if i%2 else -.1) for i in range(100)], "spread":float("nan")})
            source=root/"bars.parquet"
            data.to_parquet(source,index=False)
            command=[sys.executable,"-I",str(HERE/"run_strategy.py"),str(source),str(root/"output"),"--mode","prototype","--tick-size",".01","--point",".01","--spread-floor",".2","--slippage",".03"]
            result=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            manifest=json.loads((root/"output"/"manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["rows"],100)
            self.assertEqual(manifest["missing_spread"],100)
            self.assertEqual(manifest["mode"],"prototype")
            self.assertEqual(len(manifest["data_sha256"]),64)
            for name in ("trades","signals","states","journal"):
                self.assertTrue((root/"output"/(name+".csv")).exists())
            video_command=command.copy()
            video_command[4]=str(root/"video_output")
            video_command[6]="video-entry"
            video_result=subprocess.run(video_command,capture_output=True,text=True)
            self.assertEqual(video_result.returncode,0,video_result.stderr)
            video_manifest=json.loads((root/"video_output"/"manifest.json").read_text(encoding="utf-8"))
            self.assertIn("video_entries.py",video_manifest["source_sha256"])
            for mode in ("reconstructed","reconstructed-fixed","qualified"):
                integrated_command=command.copy()
                integrated_command[4]=str(root/mode)
                integrated_command[6]=mode
                integration=subprocess.run(integrated_command,capture_output=True,text=True)
                self.assertEqual(integration.returncode,0,integration.stderr)
                integrated_manifest=json.loads((root/mode/"manifest.json").read_text(encoding="utf-8"))
                self.assertIn("context.py",integrated_manifest["source_sha256"])
                self.assertEqual(integrated_manifest["summary"]["management_mode"],"managed" if mode in ("reconstructed","qualified") else "fixed")
            again=subprocess.run(command,capture_output=True,text=True)
            self.assertNotEqual(again.returncode,0)
            self.assertIn("already exists",again.stderr)

if __name__=="__main__":
    unittest.main()
