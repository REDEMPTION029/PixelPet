"""Automatic action cadence; independent from clip FPS and focus countdowns."""
import math

DEFAULT_INTERVALS={'idle':10,'peek':10,'random':45,'walk':10,'sleep':180}
INTERVAL_CHOICES=(0,1,2,3,5,10,15,20,30,45,60,90,120,180,300,600)
FREQUENCIES=(0,.25,.5,1,1.5,2)


class AnimationTiming:
    def __init__(self,config):
        self.frequency=config['animation_frequency']
        self.intervals={kind:config[f'{kind}_interval'] for kind in DEFAULT_INTERVALS}

    def delay(self,kind):
        seconds=self.intervals[kind]
        return seconds/self.frequency if seconds and self.frequency else math.inf

    def describe(self, kind, meta=None):
        if not self.intervals[kind]:
            return '单项已关闭'
        if not self.frequency:
            return f'统一暂停（保留基础 {self.intervals[kind]} 秒）'
        delay = self.delay(kind)
        if meta:
            times = meta.get('frame_durations_ms', [])
            cycle = sum(times) / 1000
            period = max(delay, cycle)
            hold = (times[0] / 1000 + max(0, delay - cycle)) if times else 0
            return f'{period:g} 秒一轮 · 首帧静止 {hold:g} 秒'
        return f'约 {delay:g} 秒后检查'
