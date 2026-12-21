"""不画整条,只看几个时刻:取当前帧、智能体看时间线。画的、量的都是序列原尺寸,和监视器停在那一刻是同一个样子。"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

from app.media.film.footage import prepare_footage
from app.media.film.page import FilmPage, decodable_codecs, open_film_page
from app.media.film.work import FilmWork
from app.media.render_plan import RenderPlan


@contextmanager
def open_film(plan: RenderPlan, resolve: Callable[[str], Path], times: list[float]) -> Generator[FilmPage]:
    """把这条时间线装进一张页,`times` 是打算看的那几个时刻 —— 只有它们用得上的素材会备好。"""
    codecs = decodable_codecs()
    with tempfile.TemporaryDirectory(prefix="mosael-stills-") as tmp, open_film_page() as page:
        page.load(plan, prepare_footage(plan.picture, resolve, FilmWork(Path(tmp)), codecs, times=times), resolve)
        yield page


def render_still(plan: RenderPlan, resolve: Callable[[str], Path], target: Path, at: float) -> None:
    """`at` 这一刻的画面存成一张 JPEG。"""
    with open_film(plan, resolve, [at]) as page:
        target.write_bytes(page.still(at, "image/jpeg"))
