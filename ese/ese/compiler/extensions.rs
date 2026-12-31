// 调用期间持有连续输入。数组结果只在调用成功且通过数值检查后返回给策略。
fn bind(names: &[&str], mut args: Vec<Value>, mut kw: Keywords) -> Result<Vec<Value>, String> {
    if args.len() + kw.len() != names.len() {
        return Err("扩展参数数量不符".into());
    }
    for &key in &names[args.len()..] {
        let pos = kw
            .iter()
            .position(|(s, _)| s == key)
            .ok_or_else(|| format!("扩展缺少参数 {key}"))?;
        args.push(kw.remove(pos).1);
    }
    Ok(args)
}

fn buffer(value: &Value, float: bool) -> Result<Array, String> {
    if let Value::Array(a) = value {
        if float != matches!(a.data, Buffer::F(_)) {
            return Err("数组类型与扩展签名不一致".into());
        }
        return Ok(a.clone());
    }
    if !matches!(value, Value::List(_) | Value::Tuple(_)) {
        return Err("扩展需要数组".into());
    }
    let mut items = value.items()?;
    let mut shape = vec![items.len()];
    if let Some(first @ (Value::List(_) | Value::Tuple(_))) = items.first() {
        let width = first.items()?.len();
        shape.push(width);
        let mut flat = Vec::new();
        for row in items {
            let row = row.items()?;
            if row.len() != width {
                return Err("扩展需要矩形数组".into());
            }
            flat.extend(row);
        }
        items = flat;
    }
    let data = if float {
        Buffer::F(items.iter().map(Value::number).collect::<Result<_, _>>()?)
    } else {
        let mut values = Vec::with_capacity(items.len());
        for item in items {
            values.push(i64::try_from(item.integer()?).map_err(|_| "扩展 i64 数组元素溢出")?);
        }
        Buffer::I(values)
    };
    Ok(Array { shape, data })
}
