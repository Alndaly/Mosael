"""`python -m app.cli …`(开发环境)。打包版走 run_backend:`mosael-backend …`,桌面版装的 `mosael` 也指向它。"""

from app.cli import main

raise SystemExit(main())
