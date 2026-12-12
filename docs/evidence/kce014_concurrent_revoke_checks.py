"""并发验收判定的纯合成负测；不启动MCP/BM/模型。"""
from copy import deepcopy
import json
from types import SimpleNamespace
from kce014_concurrent_revoke import collect_response, safe_error_response, no_old_values


def main():
    value = dict(request_id='req-'+'a'*32, ok=False,
        error=dict(code='FORBIDDEN', message='请求未完成；不自动重试写入'), untrusted_data=True)
    def response(data, text=None, error=True):
        return SimpleNamespace(is_error=error, structured_content=data,
            content=[SimpleNamespace(type='text', text=json.dumps(data, ensure_ascii=False) if text is None else text)])
    records = []
    assert collect_response(response(value), records) == value
    assert safe_error_response(records[-1], ('FORBIDDEN',))
    partial = '{"leaked":"KCE012_READ_PROOF'
    try:
        collect_response(response(value, text=partial), records)
    except ValueError:
        pass
    else:
        raise AssertionError('malformed response accepted')
    assert records[-1]['text'] == partial and records[-1]['structured'] == value and records[-1]['parse_error']
    for changed in (dict(value, data='KCE012_READ_PROOF'), dict(value, content='old snippet'),
                    dict(value, error=dict(code='FORBIDDEN', message='old snippet'))):
        collect_response(response(changed), records)
        assert not safe_error_response(records[-1], ('FORBIDDEN',))
    collect_response(response(value, error=False), records)
    assert not safe_error_response(records[-1], ('FORBIDDEN',))
    # 后续error/search输出任一复制旧数据都拒绝，不只检查竞态那一条。
    rows = []
    for _ in range(6):
        collect_response(response(value), rows)
    assert all(no_old_values(row, ('KCE012_READ_PROOF',)) for row in rows)
    for index in range(6):
        changed = deepcopy(rows)
        changed[index]['structured']['extra'] = 'KCE012_READ_PROOF'
        assert not all(no_old_values(row, ('KCE012_READ_PROOF',)) for row in changed)
    print('raw malformed responses retained; every revoked output/extra payload/SDK error flag checked; no server calls')


if __name__ == '__main__':
    main()
