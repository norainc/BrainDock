# KCE 自定义 Schema
JSON Schema Draft 2020-12；YAML frontmatter/manifest 解析为 JSON 后校验。Schema 只做结构验证，正式发布的来源非空（source 原始条目可无 sources）、审查者、日期/归属、版本冲突、关系目标和权限须额外 service 验证。BM frontmatter 保留字段可能需要适配，APM schema 不等同于本规范。事件中不存在原始 query/参数/输出字段；禁止通过自由文本字段传输敏感内容。依赖版本约束和来源许可等高级字段在 G0 后扩展。示例为合成 draft，不作为真实证据。
