import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from engine import video_filter, profiles, pace, calibration_input

class VideoSettingsTests(unittest.TestCase):
    def test_original_bandwidth_unchanged_and_quality_increases(self):
        self.assertEqual(profiles['smooth'][:3],(30,.085,2200))
        self.assertEqual(profiles['stable'][:3],(20,.12,1600))
        self.assertEqual(profiles['quality'][0],30)
        self.assertGreater(profiles['quality'][2],profiles['smooth'][2])
        self.assertLessEqual(profiles['quality'][2],2500)
        self.assertEqual(profiles['quality'][4],profiles['smooth'][4])
        self.assertLess(profiles['quality'][3],profiles['smooth'][3])
    def test_centered_fill_crops_instead_of_padding(self):
        self.assertIn('decrease',video_filter('fit','bicubic'))
        self.assertIn('pad=1280:720:(ow-iw)/2:(oh-ih)/2',video_filter('fit','bicubic'))
        self.assertIn('increase',video_filter('fill','lanczos'))
        self.assertIn('crop=1280:720',video_filter('fill','lanczos'))
        self.assertNotIn('force_original_aspect_ratio',video_filter('stretch','bicubic'))
    def test_late_frame_resets_deadline_without_a_burst(self):
        due,late=pace(1.0,0.97,1.14,1/30)
        self.assertEqual(due,1.14)
        self.assertTrue(late)
        second,rebase=pace(due+1/30,due,1.141,1/30)
        self.assertAlmostEqual(second,1.14+1/30)
        self.assertFalse(rebase)
        scheduled,_=pace(2.0,1.997,2.001,1/30)
        self.assertGreaterEqual(scheduled,1.997+.8/30)
    def test_calibration_source_is_generated(self):
        args=calibration_input('30')
        self.assertIn('lavfi',args)
        self.assertNotIn('desktop',args)
        self.assertIn('drawbox=x=0:y=0',args[-1])
