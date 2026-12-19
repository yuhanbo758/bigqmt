# -*- coding: utf-8 -*-
"""离线生成独立桥接项目；只复制白名单模板，不运行服务、不接触部署配置。"""
import argparse
import ast
import hashlib
import json
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_ROOT = SKILL_ROOT / 'assets' / 'standard_bridge'
MANIFEST_PATH = SKILL_ROOT / 'assets' / 'template_manifest.json'
FILES = ('qmt_bridge_server.py', 'bridge_client.py', 'example_data.py', 'example_order.py',
         'example_events.py', 'check_runtime.py', 'validate_source.py', 'test_server.py',
         'test_client.py', 'README.md', 'DEPLOYMENT.md', 'API.md', 'TRADING_AND_EVENTS.md', 'TESTING.md')


def load_templates():
    """先检查全部来源，确保模板没有被填入真实配置，再开始写目标。"""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    if manifest.get('template_format') != 1 or set(manifest.get('files', {})) != set(FILES):
        raise ValueError('模板清单不匹配，请校验Skill安装内容')
    contents = {}
    for name in FILES:
        path = TEMPLATE_ROOT / name
        if path.is_symlink():
            raise ValueError('模板文件不能是指向外部的符号链接')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest['files'][name]:
            raise ValueError('模板哈希不一致: ' + name)
        text = raw.decode('utf-8-sig')
        if name.endswith('.py'):
            # 按开发源码实际字节编译，并额外验证旧版语法。
            ast.parse(text, filename=name, feature_version=(3, 6))
            compile(raw, name, 'exec')
        if name == 'qmt_bridge_server.py':
            if not text.startswith('# -*- coding: utf-8 -*-'):
                raise ValueError('开发源码须保留UTF-8声明')
            deployment = text.replace('coding: utf-8', 'coding: gbk', 1)
            compile(deployment.encode('gbk'), name, 'exec')
            if deployment.encode('gbk').decode('gbk') != deployment:
                raise ValueError('服务端GBK往返失败')
            values = {}
            for node in ast.parse(text).body:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            try:
                                values[target.id] = ast.literal_eval(node.value)
                            except (ValueError, TypeError):
                                pass
            for key in ('NORMAL_ACCOUNT_ID', 'CREDIT_ACCOUNT_ID', 'DB_PATH', 'BRIDGE_ACCESS_TOKEN'):
                if values.get(key) != '':
                    raise ValueError('模板敏感配置必须留空: ' + key)
            for key in ('ENABLE_NORMAL_ACCOUNT', 'ENABLE_CREDIT_ACCOUNT', 'BRIDGE_ALLOW_LIVE_ORDERS'):
                if values.get(key) is not False:
                    raise ValueError('模板账户及真实报单必须默认关闭: ' + key)
        if name == 'bridge_client.py':
            for node in ast.parse(text).body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEFAULT_TOKEN' for t in node.targets):
                    if ast.literal_eval(node.value) != '':
                        raise ValueError('客户端模板令牌必须为空')
        contents[name] = raw
    return contents, manifest


def generate(output):
    target = Path(output).expanduser().resolve()
    # 禁止写回Skill目录；个性化配置应始终留在生成项目里。
    if target == SKILL_ROOT or SKILL_ROOT in target.parents:
        raise ValueError('生成目录不能位于Skill内部，请选择外部新目录')
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError('目标必须是新目录或空目录，不覆盖已有项目')
    contents, manifest = load_templates()
    target.mkdir(parents=True, exist_ok=True)
    # 使用独占写入，避免检查后其他进程创建文件时被覆盖；失败保留现场供检查。
    for name, raw in contents.items():
        with (target / name).open('xb') as f:
            f.write(raw)
    result = {'template_format': 1, 'files': manifest['files'],
              'note': '生成仅复制源码与文档，不代表已部署、已提交或已成交'}
    with (target / 'GENERATED_MANIFEST.json').open('x', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线生成完整通用大QMT桥接项目')
    parser.add_argument('--output', required=True, help='Skill外部的新目录或空目录')
    args = parser.parse_args(argv)
    try:
        result = generate(args.output)
    except (OSError, ValueError, SyntaxError) as exc:
        # 不输出实际部署配置；文件系统错误只报告类型，不回显个人路径。
        print(json.dumps({'status': 'error', 'message': type(exc).__name__ if isinstance(exc, OSError) else str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({'status': 'success', 'file_count': len(result['files']) + 1,
                      'note': result['note']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
