//! Direct conversion between borrowed kernel records and the strategy runtime.
//! Use the existing serde field declarations without a JSON tree, textual ID
//! keys, lossy floating-point coercion, or a second copy to freeze the result.
use crate::{
    error,
    values::{Value, V},
    Json, Res,
};
use serde::{
    de::{
        value::{Error, MapDeserializer, SeqDeserializer},
        DeserializeOwned, IntoDeserializer, Visitor,
    },
    ser::{self, Impossible, SerializeMap, SerializeSeq, SerializeStruct},
    Deserialize, Deserializer, Serialize, Serializer,
};

pub fn view<T: Serialize + ?Sized>(v: &T) -> V {
    v.serialize(Direct).map_err(error)
}

pub fn read<T: DeserializeOwned>(v: &Value) -> Res<T> {
    T::deserialize(v).map_err(error)
}

// Only user-edited checkpoints and journal labels use a JSON representation.
pub fn json_value(x: &Value) -> Res<Json> {
    Ok(match x {
        Value::None => Json::Null,
        Value::Bool(b) => Json::Bool(*b),
        Value::Int(i) => serde_json::json!(i),
        Value::Fixed(i, _) => serde_json::json!(i),
        Value::Float(f) if f.is_finite() => serde_json::json!(f),
        Value::Str(s) => Json::String(s.clone()),
        Value::Published(reader) => reader
            .0
            .as_any()
            .downcast_ref::<crate::workspace::View>()
            .ok_or("不能将只读策略通道写入状态")?
            .raw()?,
        Value::Tuple(_) | Value::List(_) => {
            Json::Array(x.items()?.iter().map(json_value).collect::<Res<_>>()?)
        }
        Value::Map(_) | Value::View(_) | Value::Indexed(_) | Value::Market { .. } => {
            let mut map = serde_json::Map::new();
            for (k, v) in x.entries()? {
                let key = match k {
                    Value::Str(s) => s,
                    Value::Int(i) => i.to_string(),
                    _ => return Err("内核映射键须为字符串或整数".into()),
                };
                if map.insert(key, json_value(&v)?).is_some() {
                    return Err("内核映射键重复".into());
                }
            }
            Json::Object(map)
        }
        _ => return Err("内核接口不支持此类型".into()),
    })
}

type Result<T> = std::result::Result<T, Error>;
struct Direct;
struct Sequence(Vec<Value>);
struct Record(Vec<(Value, Value)>);

macro_rules! integers {
    ($($method:ident: $type:ty),*) => {$(
        fn $method(self, n: $type) -> Result<Value> { Ok(Value::Int(n.into())) }
    )*};
}

impl Serializer for Direct {
    type Ok = Value;
    type Error = Error;
    type SerializeSeq = Sequence;
    type SerializeTuple = Sequence;
    type SerializeTupleStruct = Sequence;
    type SerializeTupleVariant = Impossible<Value, Error>;
    type SerializeMap = Record;
    type SerializeStruct = Record;
    type SerializeStructVariant = Impossible<Value, Error>;

    integers!(serialize_u8:u8,serialize_u16:u16,serialize_u32:u32,serialize_u64:u64,
        serialize_i8:i8,serialize_i16:i16,serialize_i32:i32,serialize_i64:i64,serialize_i128:i128);

    fn serialize_bool(self, v: bool) -> Result<Value> {
        Ok(Value::Bool(v))
    }
    fn serialize_str(self, v: &str) -> Result<Value> {
        Ok(Value::str(v))
    }
    fn serialize_char(self, v: char) -> Result<Value> {
        Ok(Value::Str(v.into()))
    }
    fn serialize_f32(self, v: f32) -> Result<Value> {
        self.serialize_f64(v.into())
    }
    fn serialize_f64(self, v: f64) -> Result<Value> {
        Ok(Value::Float(v))
    }
    fn serialize_bytes(self, v: &[u8]) -> Result<Value> {
        v.serialize(self)
    }
    fn serialize_none(self) -> Result<Value> {
        Ok(Value::None)
    }
    fn serialize_unit(self) -> Result<Value> {
        Ok(Value::None)
    }
    fn serialize_unit_struct(self, _: &'static str) -> Result<Value> {
        Ok(Value::None)
    }
    fn serialize_unit_variant(self, _: &'static str, _: u32, name: &'static str) -> Result<Value> {
        self.serialize_str(name)
    }
    fn serialize_some<T: Serialize + ?Sized>(self, v: &T) -> Result<Value> {
        v.serialize(self)
    }
    fn serialize_newtype_struct<T: Serialize + ?Sized>(
        self,
        _: &'static str,
        v: &T,
    ) -> Result<Value> {
        v.serialize(self)
    }
    fn serialize_newtype_variant<T: Serialize + ?Sized>(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: &T,
    ) -> Result<Value> {
        Err(ser::Error::custom("不支持枚举参数"))
    }
    fn serialize_seq(self, n: Option<usize>) -> Result<Sequence> {
        Ok(Sequence(Vec::with_capacity(n.unwrap_or(0))))
    }
    fn serialize_tuple(self, n: usize) -> Result<Sequence> {
        self.serialize_seq(Some(n))
    }
    fn serialize_tuple_struct(self, _: &'static str, n: usize) -> Result<Sequence> {
        self.serialize_seq(Some(n))
    }
    fn serialize_tuple_variant(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeTupleVariant> {
        Err(ser::Error::custom("不支持枚举参数"))
    }
    fn serialize_map(self, n: Option<usize>) -> Result<Record> {
        Ok(Record(Vec::with_capacity(n.unwrap_or(0))))
    }
    fn serialize_struct(self, _: &'static str, n: usize) -> Result<Record> {
        self.serialize_map(Some(n))
    }
    fn serialize_struct_variant(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeStructVariant> {
        Err(ser::Error::custom("不支持枚举参数"))
    }
}

macro_rules! sequence {
    ($kind:ident, $method:ident) => {
        impl ser::$kind for Sequence {
            type Ok = Value;
            type Error = Error;
            fn $method<T: Serialize + ?Sized>(&mut self, v: &T) -> Result<()> {
                self.0.push(v.serialize(Direct)?);
                Ok(())
            }
            fn end(self) -> Result<Value> {
                Ok(Value::Tuple(self.0))
            }
        }
    };
}
sequence!(SerializeSeq, serialize_element);
sequence!(SerializeTuple, serialize_element);
sequence!(SerializeTupleStruct, serialize_field);

impl SerializeMap for Record {
    type Ok = Value;
    type Error = Error;
    fn serialize_key<T: Serialize + ?Sized>(&mut self, k: &T) -> Result<()> {
        self.0.push((k.serialize(Direct)?, Value::None));
        Ok(())
    }
    fn serialize_value<T: Serialize + ?Sized>(&mut self, v: &T) -> Result<()> {
        self.0
            .last_mut()
            .ok_or_else(|| <Error as ser::Error>::custom("缺少映射键"))?
            .1 = v.serialize(Direct)?;
        Ok(())
    }
    fn end(self) -> Result<Value> {
        // Integer fields retain their numeric order from the kernel BTreeMap.
        if matches!(self.0.first(), Some((Value::Int(_), _)))
            && self.0.windows(2).all(
                |pairs| matches!((&pairs[0].0,&pairs[1].0),(Value::Int(a),Value::Int(b)) if a<b),
            )
        {
            Ok(Value::Indexed(self.0.into()))
        } else {
            Ok(Value::View(self.0.into()))
        }
    }
}
impl SerializeStruct for Record {
    type Ok = Value;
    type Error = Error;
    fn serialize_field<T: Serialize + ?Sized>(&mut self, k: &'static str, v: &T) -> Result<()> {
        self.0.push((Value::str(k), v.serialize(Direct)?));
        Ok(())
    }
    fn end(self) -> Result<Value> {
        SerializeMap::end(self)
    }
}

// Runtime containers are borrowed only for the duration of a conversion. The
// result owns all fields, so a strategy cannot change an already submitted row.
impl<'de> IntoDeserializer<'de, Error> for &Value {
    type Deserializer = Self;
    fn into_deserializer(self) -> Self {
        self
    }
}
impl<'de> Deserializer<'de> for &Value {
    type Error = Error;
    fn deserialize_any<A: Visitor<'de>>(self, visitor: A) -> Result<A::Value> {
        match self {
            Value::None => visitor.visit_unit(),
            Value::Bool(b) => visitor.visit_bool(*b),
            Value::Fixed(n, _) => visitor.visit_i64(*n),
            Value::Int(n) if *n >= 0 => {
                visitor.visit_u64(u64::try_from(*n).map_err(serde::de::Error::custom)?)
            }
            Value::Int(n) => {
                visitor.visit_i64(i64::try_from(*n).map_err(serde::de::Error::custom)?)
            }
            Value::Str(s) => visitor.visit_str(s),
            Value::Tuple(a) => SeqDeserializer::new(a.iter()).deserialize_any(visitor),
            Value::List(a) => SeqDeserializer::new(a.borrow().iter()).deserialize_any(visitor),
            Value::Map(a) => MapDeserializer::new(a.borrow().iter().map(|(k, v)| (k, v)))
                .deserialize_any(visitor),
            Value::View(a) | Value::Indexed(a) => {
                MapDeserializer::new(a.iter().map(|(k, v)| (k, v))).deserialize_any(visitor)
            }
            _ => Err(serde::de::Error::custom("策略返回值类型无效")),
        }
    }
    fn deserialize_option<A: Visitor<'de>>(self, visitor: A) -> Result<A::Value> {
        if matches!(self, Value::None) {
            visitor.visit_none()
        } else {
            visitor.visit_some(self)
        }
    }
    fn deserialize_struct<A: Visitor<'de>>(
        self,
        _: &'static str,
        _: &'static [&'static str],
        visitor: A,
    ) -> Result<A::Value> {
        // A same-length positional tuple must not substitute for a declaration.
        if matches!(self, Value::Map(_) | Value::View(_)) {
            self.deserialize_any(visitor)
        } else {
            Err(serde::de::Error::custom("策略声明须为字段映射"))
        }
    }
    serde::forward_to_deserialize_any! {
        bool i8 i16 i32 i64 i128 u8 u16 u32 u64 u128 f32 f64 char str string bytes
        byte_buf unit unit_struct newtype_struct seq tuple tuple_struct map enum
        identifier ignored_any
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn integer_ids_remain_numeric_and_bool_is_not_a_quantity() {
        let data = std::collections::BTreeMap::from([(2u64, 1i64), (10, -1)]);
        let v = view(&data).unwrap();
        assert_eq!(v.items().unwrap(), vec![Value::Int(2), Value::Int(10)]);
        assert_eq!(
            read::<std::collections::BTreeMap<u64, i64>>(&v).unwrap(),
            data
        );
        assert!(read::<u32>(&Value::Bool(true)).is_err());
        assert!(read::<u32>(&Value::Int(i128::MAX)).is_err());
        assert_eq!(read::<u64>(&Value::Int(u64::MAX.into())).unwrap(), u64::MAX);
    }
}
