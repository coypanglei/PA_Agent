import json,collections
from pathlib import Path
p=Path(__file__).resolve().parent/'note_alignment.json'; d=json.loads(p.read_text(encoding='utf-8')); rs=d['frames']; es=d['episode_summaries']
assert len(rs)==462 and len(es)==33 and all(e['screenshots_found']==14 for e in es)
assert all(e['ffmpeg_return_code']==0 for e in es)
assert all(r['storyboard_identity_exact'] and r['proposed_within_duration'] for r in rs)
assert sum(r['storyboard_tile_black'] for r in rs)==26 and all(r['proposed_time'] is None for r in rs if r['storyboard_tile_black'])
print('CHECKS_OK')
print('candidate_incomplete',[(e['episode'],e['candidate_seconds_requested'],e['candidate_seconds_decoded']) for e in es if not e['candidate_window_complete']])
print('offsets_nonblack',dict(collections.Counter(r['index_offset'] for r in rs if not r['storyboard_tile_black'])))
print('quality',d['quality_counts'],'ambiguous_nonblack',d['ambiguous_count'])
print('E01_tile11',[r for r in rs if r['episode']==1 and r['tile']==11])