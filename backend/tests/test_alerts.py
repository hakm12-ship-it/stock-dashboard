"""Persistent alert regressions. Providers and all external sends are mocked."""

import importlib.util
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import routers.alerts as A

NIGHT = datetime(2026, 8, 6, 3, 0, tzinfo=A.KST)
DAY = datetime(2026, 8, 6, 10, 0, tzinfo=A.KST)


class _Base(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "notifications.sqlite3"
        self.env = patch.dict(os.environ, {"NOTIFICATION_STATE_PATH": str(self.path),
                                          "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.restart()

    def restart(self):
        """A fresh router module has no memory of the previous process."""
        spec = importlib.util.spec_from_file_location("restarted_alerts", A.__file__)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        self.api.notify = lambda text: (self.sent.append(text), {"telegram": True, "kakao": False})[1]

    def _at(self, now):
        real = self.api.datetime

        class Fake(real):
            @classmethod
            def now(cls, tz=None):
                return now

        return real, Fake

    def night(self, gap, now=NIGHT, worst=None):
        """worst = 이 밤에 가장 크게 벌어졌던 갭 (perp 캔들에서 복원되는 값)."""
        self.api.api_night_price = lambda code: {
            "available": True, "gapPct": gap,
            "krxClose": 1_668_000, "krw": 1_668_000 * (1 + gap / 100),
        }
        self.api.night_gap_extreme = lambda code, since: gap if worst is None else worst
        real, fake = self._at(now)
        self.api.datetime = fake
        try:
            return self.api.api_night_alert_check()
        finally:
            self.api.datetime = real

    def day(self, pct, now=DAY, high=None, low=None, fut=0.5,
            fut_high=None, fut_low=None, kospi=0.5, kospi_low=None, after=None):
        """high/low = 당일 고가·저가의 등락률. 재시작 후 상태 복원에 쓰인다.

        after = 기준 시각으로부터 흐른 초. 사이드카·서킷의 1분 지속 요건을
        시험하려면 호출마다 시간을 흘려보내야 한다.
        """
        if after is not None:
            now = DAY + timedelta(seconds=after)
        self.api.realtime_quote = lambda code: {
            "changePct": pct, "last": 1_668_000,
            "highPct": pct if high is None else high,
            "lowPct": pct if low is None else low,
        }

        def idx(name):
            if name == "FUT":
                return {"changePct": fut, "last": 100,
                        "highPct": fut if fut_high is None else fut_high,
                        "lowPct": fut if fut_low is None else fut_low}
            return {"changePct": kospi, "last": 100,
                    "highPct": kospi, "lowPct": kospi if kospi_low is None else kospi_low}

        self.api.realtime_index = idx
        real, fake = self._at(now)
        self.api.datetime = fake
        try:
            return self.api.api_market_alert_check()
        finally:
            self.api.datetime = real


class 야간갭(_Base):
    def test_재시작_직후_첫_확인은_알리지_않는다(self):
        self.night(-5.47)
        self.assertEqual(self.sent, [])

    def test_갭이_줄어들면_알리지_않는다(self):
        self.night(-5.47)          # 프라이밍
        self.night(-4.51)
        self.night(-4.13)
        self.assertEqual(self.sent, [])

    def test_재시작을_끼워도_줄어드는_갭은_조용하다(self):
        """실제로 났던 증상 그대로."""
        self.night(-5.47)
        self.restart()
        self.night(-4.51)
        self.restart()
        self.night(-4.13)
        self.assertEqual(self.sent, [])

    def test_정말_더_벌어지면_알린다(self):
        self.night(-4.51)          # 프라이밍
        self.night(-7.20)          # 2.69%p 악화
        self.assertEqual(len(self.sent), 1)
        self.assertIn("-7.20%", self.sent[0])

    def test_방향이_뒤집히면_즉시_알린다(self):
        self.night(-4.51)
        self.night(+4.00)
        self.assertEqual(len(self.sent), 1)

    def test_임계_미만에서_재시작해도_첫_돌파를_삼키지_않는다(self):
        """프라이밍이 -1%를 기록해 버리면 -3.5%가 '1.5%p 차이'를 못 채운다."""
        self.night(-1.00)
        self.night(-3.50)
        self.assertEqual(len(self.sent), 1)

    def test_재시작_시점에_갭이_좁아져_있어도_다시_알리지_않는다(self):
        """이 밤에 이미 -7%까지 벌어졌는데 재시작 순간엔 -3%로 좁아진 상황."""
        self.night(-3.0, worst=-7.2)   # 프라이밍 — 기록은 -7.2
        self.night(-6.5, worst=-7.2)   # 아직 -7.2 안쪽
        self.assertEqual(self.sent, [])
        self.night(-9.0, worst=-9.0)   # 진짜로 더 벌어졌다
        self.assertEqual(len(self.sent), 1)

    def test_야간_시간대가_아니면_건너뛴다(self):
        r = self.night(-9.0, now=datetime(2026, 8, 6, 12, 0, tzinfo=A.KST))
        self.assertFalse(r["checked"])
        self.assertEqual(self.sent, [])


class 야간세션경계(unittest.TestCase):
    def test_자정을_넘어도_같은_밤이다(self):
        """자정 기준으로 나누면 00:00에 같은 갭으로 알림이 한 번 더 간다."""
        d = lambda h, day=6: datetime(2026, 8, day, h, 0, tzinfo=A.KST)  # noqa: E731
        self.assertEqual(A._night_session(d(23, 6)), A._night_session(d(1, 7)))
        self.assertEqual(A._night_session(d(8, 7)), "2026-08-06")   # 개장 전은 전날 밤
        self.assertEqual(A._night_session(d(16, 7)), "2026-08-07")  # 마감 후는 그날 밤

    def test_야간_시간대는_16시부터_다음날_8시30분까지(self):
        d = lambda h, m=0: datetime(2026, 8, 6, h, m, tzinfo=A.KST)  # noqa: E731
        for t in (d(16), d(23, 59), d(0), d(8, 30)):
            self.assertTrue(A._night_open(t), t)
        for t in (d(8, 31), d(12), d(15, 59)):
            self.assertFalse(A._night_open(t), t)


class 사이드카(_Base):
    """조건이 1분 지속돼야 발동한다. 매도·매수 각각 하루 한 번뿐이다."""

    def test_스치듯_닿았다_빠지면_알리지_않는다(self):
        self.day(0, fut=0.5)                   # 프라이밍
        self.day(0, fut=-5.18, after=0)        # 도달 — 아직 1분 안 됨
        self.assertEqual(self.sent, [])
        self.day(0, fut=-4.0, after=60)        # 1분 뒤엔 이미 빠져나감
        self.assertEqual(self.sent, [])

    def test_1분_지속되면_알린다(self):
        self.day(0, fut=0.5)
        self.day(0, fut=-5.18, after=0)
        self.assertEqual(self.sent, [])
        self.day(0, fut=-5.20, after=60)       # 1분 내내 유지
        self.assertEqual(len(self.sent), 1)
        self.assertIn("지속", self.sent[0])

    def test_같은_방향은_하루에_한_번만(self):
        self.day(0, fut=0.5)
        self.day(0, fut=-5.18, after=0)
        self.day(0, fut=-5.20, after=60)       # 알림 1
        self.assertEqual(len(self.sent), 1)
        self.day(0, fut=-4.0, after=120)       # 조건 이탈
        self.day(0, fut=-5.14, after=180)      # 다시 도달
        self.day(0, fut=-5.14, after=240)      # 또 1분 지속 — 그래도 조용
        self.assertEqual(len(self.sent), 1)

    def test_재시작해도_오늘_이미_도달했으면_다시_알리지_않는다(self):
        """실제로 났던 증상: 10:06에 알리고 11:30 배포 후 또 알렸다."""
        self.day(0, fut=-4.0, fut_low=-6.12)              # 프라이밍
        self.day(0, fut=-5.14, fut_low=-6.12, after=60)
        self.day(0, fut=-5.14, fut_low=-6.12, after=120)
        self.assertEqual(self.sent, [])

    def test_반대_방향은_따로_한_번_알린다(self):
        self.day(0, fut=-5.2, fut_low=-5.2)                            # 프라이밍
        self.day(0, fut=+5.3, fut_high=5.3, fut_low=-5.2, after=0)
        self.day(0, fut=+5.4, fut_high=5.4, fut_low=-5.2, after=60)
        self.assertEqual(len(self.sent), 1)


class 서킷브레이커(_Base):
    def test_1분_지속되고_새_단계이며_발송간격을_지켰을때_알린다(self):
        self.day(0, kospi=-1.0)                    # 프라이밍
        self.day(0, kospi=-8.5, after=0)           # 1단계 도달
        self.assertEqual(self.sent, [])
        self.day(0, kospi=-8.6, after=60)          # 1분 지속 -> 알림
        self.assertEqual(len(self.sent), 1)
        self.day(0, kospi=-9.0, after=120)         # 같은 단계 -> 조용
        self.assertEqual(len(self.sent), 1)
        self.day(0, kospi=-15.5, after=3600)       # 2단계 도달
        self.day(0, kospi=-15.6, after=3660)       # 첫 발송으로부터 1시간
        self.assertEqual(len(self.sent), 2)

    def test_재시작해도_오늘_밟은_단계는_다시_알리지_않는다(self):
        self.day(0, kospi=-3.0, kospi_low=-8.6)              # 저가가 이미 1단계
        self.day(0, kospi=-8.7, kospi_low=-8.7, after=60)
        self.day(0, kospi=-8.7, kospi_low=-8.7, after=120)
        self.assertEqual(self.sent, [])


class 장중급변(_Base):
    def test_휴장과_시간_미확인일에는_시세를_요청하지_않는다(self):
        for day in ("2026-12-25", "2026-12-26", "2027-01-04", "2028-01-03"):
            now = datetime.fromisoformat(day + "T10:30:00+09:00")
            with self.subTest(day=day), patch.object(self.api, "datetime", self._at(now)[1]), patch.object(self.api, "realtime_quote") as quote:
                self.assertFalse(self.api.api_market_alert_check()["checked"])
                quote.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_특별거래일에는_변경된_개장과_마감_시각을_따른다(self):
        for clock, expected in (("09:59", False), ("10:00", True), ("16:29", True), ("16:30", False)):
            with self.subTest(clock=clock):
                self.assertEqual(A._krx_open(datetime.fromisoformat(f"2026-11-19T{clock}:00+09:00")), expected)

    def test_재시작_직후_이미_넘어선_계단을_다시_알리지_않는다(self):
        self.day(5.77)
        self.assertEqual(self.sent, [])
        self.day(5.77)
        self.assertEqual(self.sent, [])

    def test_다음_계단을_넘으면_알린다(self):
        self.day(5.77)   # 프라이밍
        self.day(10.4)
        self.assertEqual(len(self.sent), 1)

    def test_정규장이_아니면_건너뛴다(self):
        r = self.day(9.9, now=datetime(2026, 8, 6, 22, 0, tzinfo=A.KST))
        self.assertFalse(r["checked"])
        self.assertEqual(self.sent, [])

    def test_재시작_시점에_계단_아래로_물러나_있어도_다시_알리지_않는다(self):
        """지금 값만 보고 기록하면 여기서 중복이 난다.

        오늘 이미 +5.8%를 찍었는데 재시작 순간엔 +3%로 물러나 있는 상황.
        '지금 +3% -> 계단 0'으로 기록하면, 다시 +5.2%가 될 때 새로 넘은 것처럼
        알린다. 당일 고가(+5.8%)를 보고 기록해야 조용하다.
        """
        self.day(3.0, high=5.8, low=-0.5)   # 프라이밍
        self.assertEqual(self.sent, [])
        self.day(5.2, high=5.8, low=-0.5)   # 고가 밑이라 새 계단이 아니다
        self.assertEqual(self.sent, [])

    def test_하락도_당일_저가를_기준으로_복원한다(self):
        self.day(-2.0, high=1.0, low=-9.8)  # 오늘 이미 -5% 계단을 밟았다
        self.day(-6.0, high=1.0, low=-9.8)
        self.assertEqual(self.sent, [])
        self.day(-11.0, high=1.0, low=-11.0)  # -10% 계단은 새로 밟았다
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()
