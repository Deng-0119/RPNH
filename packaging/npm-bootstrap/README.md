# RPNH Bootstrap 0.4.0

This npm package contains the matching RPNH 0.4.0 Python controller and ordinary Basic entry. Package presence does not activate or upgrade an existing managed root. Consult the [release records](https://github.com/Deng-0119/RPNH/releases) for actual availability, validated scope and known limits.

本npm载体内置对应RPNH 0.4.0 Python控制器及普通Basic入口。已装包不等于现有托管根已激活或升级。实际发行、验证范围和限制以公开发行记录为准。

## Platform and matching offline materials

Target: Linux x86_64 (compatible WSL2), persistent CPython 3.12 with venv, Node >=20, uv. Optional connectors and other platforms retain their individual compatibility and authority conditions. Install the matching controller and compatible public dependencies according to the actual release materials. No user configuration, credentials, Registry database or enterprise application is bundled.

目标环境：Linux x86_64（兼容WSL2），支持venv的常驻CPython 3.12，Node >=20及uv。可选连接器与其他平台遵守各自实际兼容和授权条件。依实际发行材料取得匹配控制器与官方依赖；不内含用户配置、凭据、Registry DB或企业应用。

Install and inspect an authorized exact tarball in a separate environment. Choose `BASE`, `PREFIX`, `CONTROL`, `ROOT`, `MATDIR`, `DEPS8` and `TGZ` locally (new roots, already prepared dependency directory and matching candidate tarball).

```sh
npm install --prefix "$PREFIX" --offline --ignore-scripts --no-save --no-package-lock --no-audit --no-fund "$TGZ"
CORE="$PREFIX/node_modules/rpnh-bootstrap/controller/rpnh_harness-0.4.0-py3-none-any.whl"
"$BASE" -m venv "$CONTROL"
"$CONTROL/bin/python" -m pip install --no-index --no-deps "$CORE" "$DEPS8"/*.whl
"$CONTROL/bin/python" -m pip check
"$CONTROL/bin/rpnh" update materials --candidate-wheel "$CORE" --wheelhouse "$DEPS8" --python "$BASE" --output "$MATDIR/default.json"
UV_OFFLINE=1 UV_NO_INDEX=1 UV_FIND_LINKS="$DEPS8" "$PREFIX/node_modules/.bin/rpnh-bootstrap" --controller-python "$BASE" --offline -- --root "$ROOT" --candidate-wheel "$CORE" --materials "$MATDIR/default.json" --inspect-only --json
```

Inspect-only is a plan, not managed activation. For a needed new installation follow the normal explicit installer, review its plan and confirm using the native terminal. Do not alter an unrelated previous root or treat software rollback as business rollback. Actual API and model choices belong to the authorized operator.

只读计划不等激活。确需安装时使用原正常终端入口确认合法计划；不要改变无关旧根，软件回退不撤销远端业务效果。真实模型和接入由获权使用者选择。

The package is MIT licensed. See LICENSE and the Python controller's third-party notices. Historical cases attached to earlier versions are not proof of execution on this version.
