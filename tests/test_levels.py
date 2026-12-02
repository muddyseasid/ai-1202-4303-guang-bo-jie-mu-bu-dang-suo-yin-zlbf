from aircheck.primitives import Problem
from tests import Workspace


class TestEffectiveLevel(Workspace):
    def tape(self, ident, ingest_db):
        return {
            'audience': ['reader', 'reviewer'],
            'body': '午间公告补录收录台呼、气象插播和节目结尾。复制须使用同一播出时段的整段文件。',
            'closes': self.at+86400,
            'fields': {'copy_allowed': True, 'duration': 140, 'ingest_db': ingest_db,
                       'program': 'noon', 'segments': [0, 140]},
            'group': 'north',
            'key': ident,
            'label': f'午间补录全段{ident}',
            'market': 'archive',
            'opens': self.at-3600,
            'revision': 1,
            'tags': ['午间', '公告'],
        }

    def install_tapes(self, *rows):
        self.desk.stage({'batch': 'level-tapes', 'rows': list(rows)})
        return self.desk.release({'batch': 'level-tapes', 'expected': 0,
                                  'aliases': self.case['aliases'], 'at': self.at})

    def reading(self, target, event, at, data):
        return {'event': event, 'target': target, 'revision': 1, 'kind': 'reading',
                'at': at, 'data': {'schema': 'level-probe', **data}}

    def lookup(self, request, at):
        return self.desk.lookup({**self.case['normal'], 'request': request, 'at': at}, self.reader)

    def test_degraded_reading_withholds_release(self):
        # 入库电平合格但复测劣化：有效电平跌破下限，补录签不予放行。
        self.install_catalog()
        self.desk.update(self.reading('desk-a', 'degraded-probe', self.at+10,
                                      {'level_db': -53, 'noise_floor_db': -40,
                                       'valid_until': self.at+3600}))
        result = self.lookup('level-degraded', self.at+90)
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['filters'].get('LEVEL_DEGRADED'), 1)
        self.assertEqual(result['business_checks']['airtime']['dispositions']['LEVEL_DEGRADED'], 1)

    def test_effective_level_drives_ranking(self):
        # 复测改变有效电平后，补录签按有效电平接近目标值排序。
        self.install_tapes(self.tape('tape-a', -10), self.tape('tape-b', -13))
        baseline = self.lookup('level-rank-base', self.at)
        self.assertEqual([row['key'] for row in baseline['rows']], ['tape-b', 'tape-a'])
        self.desk.update(self.reading('tape-b', 'tape-b-probe', self.at+10,
                                      {'level_db': -30, 'valid_until': self.at+3600}))
        shifted = self.lookup('level-rank-shifted', self.at+90)
        self.assertEqual([row['key'] for row in shifted['rows']], ['tape-a', 'tape-b'])
        details = shifted['rows'][1]['details']
        self.assertEqual(details['readings_used'], 1)
        self.assertAlmostEqual(details['effective_db'], -21.4, places=1)
        self.assertEqual(details['ingest_db'], -13)
        levels = shifted['business_checks']['airtime']['effective_levels']
        self.assertEqual(levels['tape-b'], details['effective_db'])

    def test_reading_influence_decays_near_expiry(self):
        # 复测临近过期时权重衰减，排位回到入库电平决定的次序。
        self.install_tapes(self.tape('tape-a', -10), self.tape('tape-b', -13))
        self.desk.update(self.reading('tape-b', 'tape-b-decay', self.at+10,
                                      {'level_db': -30, 'valid_until': self.at+3600}))
        early = self.lookup('level-decay-early', self.at+90)
        self.assertEqual(early['rows'][0]['key'], 'tape-a')
        late = self.lookup('level-decay-late', self.at+3590)
        self.assertEqual([row['key'] for row in late['rows']], ['tape-b', 'tape-a'])
        details = late['rows'][0]['details']
        self.assertEqual(details['readings_used'], 1)
        self.assertAlmostEqual(details['effective_db'], -13.05, places=2)

    def test_expired_reading_is_ignored(self):
        self.install_tapes(self.tape('tape-a', -10), self.tape('tape-b', -13))
        self.desk.update(self.reading('tape-b', 'tape-b-expired', self.at+10,
                                      {'level_db': -30, 'valid_until': self.at+3600}))
        for name, moment in (('level-expiry-boundary', self.at+3600), ('level-expiry-after', self.at+3601)):
            result = self.lookup(name, moment)
            details = result['rows'][0]['details']
            self.assertEqual(result['rows'][0]['key'], 'tape-b')
            self.assertEqual(details['readings_used'], 0)
            self.assertEqual(details['effective_db'], -13.0)

    def test_new_transfer_version_retires_old_readings(self):
        # 上游更新转制版后，旧修订号上的复测不再影响签发。
        self.install_catalog()
        self.desk.update(self.reading('desk-a', 'desk-a-degraded', self.at+10,
                                      {'level_db': -53, 'noise_floor_db': -40,
                                       'valid_until': self.at+3600}))
        degraded = self.lookup('level-version-degraded', self.at+90)
        self.assertEqual(degraded['filters'].get('LEVEL_DEGRADED'), 1)
        self.desk.stage(self.case['delta'])
        self.desk.release({'batch': self.case['delta']['batch'], 'expected': 1, 'at': self.at+150})
        current = self.lookup('level-version-current', self.at+150)
        self.assertEqual(current['rows'][0]['key'], 'desk-a')
        self.assertEqual(current['rows'][0]['details']['readings_used'], 0)
        self.assertEqual(current['rows'][0]['details']['effective_db'], -11.0)

    def test_blocked_listing_ignores_readings(self):
        # 版权停用后记录不可见，补录签按当前状态签发。
        self.install_catalog()
        self.desk.update(self.reading('desk-a', 'desk-a-probe', self.at+10,
                                      {'level_db': -12, 'valid_until': self.at+3600}))
        self.desk.update({'event': 'desk-a-stop', 'target': 'desk-a', 'revision': 1,
                          'kind': 'block', 'at': self.at+30, 'data': {}})
        result = self.lookup('level-blocked', self.at+90)
        self.assertNotIn('desk-a', {row['key'] for row in result['rows']})
        self.assertNotIn('LEVEL_DEGRADED', result['filters'])

    def test_contradictory_readings_still_decide(self):
        # 读数互相矛盾时按衰减权重取确定性的加权均值，仍然给出放行结论。
        self.install_tapes(self.tape('tape-c', -12))
        self.desk.update(self.reading('tape-c', 'probe-first', self.at+10,
                                      {'level_db': -20, 'valid_until': self.at+3600}))
        self.desk.update(self.reading('tape-c', 'probe-second', self.at+20,
                                      {'level_db': -40, 'valid_until': self.at+3600}))
        first = self.lookup('level-conflict', self.at+90)
        second = self.lookup('level-conflict', self.at+90)
        self.assertEqual(first, second)
        self.assertEqual(first['rows'][0]['reason'], 'CONTINUOUS_COPY')
        details = first['rows'][0]['details']
        self.assertEqual(details['readings_used'], 2)
        self.assertGreater(details['effective_db'], -30)
        self.assertLess(details['effective_db'], -12)

    def test_noise_floor_reading_changes_effective_level(self):
        # 底噪复测侵蚀可用余量，即使电平读数缺席也会拉低有效电平。
        self.install_tapes(self.tape('tape-d', -11), self.tape('tape-e', -11))
        self.desk.update(self.reading('tape-d', 'noise-probe', self.at+10,
                                      {'noise_floor_db': -5, 'valid_until': self.at+3600}))
        self.desk.update(self.reading('tape-e', 'quiet-probe', self.at+10,
                                      {'noise_floor_db': -60, 'valid_until': self.at+3600}))
        result = self.lookup('level-noise', self.at+90)
        self.assertEqual([row['key'] for row in result['rows']], ['tape-e'])
        self.assertEqual(result['filters'].get('LEVEL_DEGRADED'), 1)
        details = result['rows'][0]['details']
        self.assertEqual(details['effective_db'], -11.0)
        self.assertEqual(details['noise_db'], -60.0)

    def test_reading_window_validation(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem, 'READING_WINDOW_REQUIRED'):
            self.desk.update(self.reading('desk-a', 'no-window', self.at+10, {'level_db': -20}))
        with self.assertRaisesRegex(Problem, 'EMPTY_READING_WINDOW'):
            self.desk.update(self.reading('desk-a', 'spent-window', self.at+10,
                                          {'level_db': -20, 'valid_until': self.at+10}))
        with self.assertRaisesRegex(Problem, 'NUMBER_OUT_OF_RANGE'):
            self.desk.update(self.reading('desk-a', 'loud-probe', self.at+10,
                                          {'level_db': -120, 'valid_until': self.at+3600}))
        with self.assertRaisesRegex(Problem, 'NUMBER_OUT_OF_RANGE'):
            self.desk.update(self.reading('desk-a', 'hot-noise', self.at+10,
                                          {'noise_floor_db': 5, 'valid_until': self.at+3600}))
        probe = self.reading('desk-a', 'plain-probe', self.at+10, {'quantity': 99})
        self.assertEqual(self.desk.update(probe)['replayed'], False)
