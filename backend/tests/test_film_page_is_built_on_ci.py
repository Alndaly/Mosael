"""画成片的那一页和浏览器在 CI 上必须有:没有的话,`draws_film` 的用例会安静地全部跳过,看着是绿的。"""

from __future__ import annotations

import os

import pytest

from app.media.film.page import check_film_page


@pytest.mark.skipif(not os.environ.get("CI"), reason="只在 CI 上要求一定能画;本机没有构建前端时可以跳过")
def test_the_film_page_is_there_on_ci() -> None:
    assert check_film_page().startswith("Chromium")
