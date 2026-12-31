//! 按 v9 原有的 Serialize 结构定位状态，热替换绑定和独立宿主共用。
//! 未选中的字段不进子树。浅读容器只辨别类型，不访问成员。
use crate::runtime::State;
use serde::ser::{self, Impossible, Serialize, Serializer};
use std::fmt;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Key<'a> {
    Name(&'a str),
    Index(usize),
}

pub(crate) enum Scalar<'a> {
    Signed(i128),
    Unsigned(u128),
    Bool(bool),
    Text(&'a str),
    Float(f64),
    Null,
}

/// 按宿主的表示直接生成输出，避免通过浮点数或整份中间文档转存。
pub(crate) trait Output: Copy {
    type Item: fmt::Debug;
    fn scalar(self, value: Scalar, kind: &'static str) -> Self::Item;
    fn container(self, map: bool) -> Self::Item;
    fn optional(self, value: Self::Item) -> Self::Item;
    fn insert(self, parent: &mut Self::Item, key: Key, item: Self::Item) -> Result<(), String>;
}

pub(crate) fn read<O: Output>(
    state: &State,
    path: &[Key],
    shallow: bool,
    output: O,
) -> Result<Option<O::Item>, String> {
    let query = |skip| Query {
        output,
        path: &path[skip..],
        shallow,
    };
    // 大批量按主体查库存、读写规则时直接使用已有索引。
    let result = match path {
        [Key::Name("gov"), Key::Name(k), ..] => state
            .public_rules()
            .1
            .get(*k)
            .ok_or(Stop::Missing)
            .and_then(|value| value.serialize(query(2))),
        [Key::Name("ledger"), Key::Name("rows"), Key::Index(e), ..] => state
            .report_ledger()
            .wire_row(*e)
            .ok_or(Stop::Missing)
            .and_then(|value| value.serialize(query(3))),
        [Key::Name("gi"), Key::Name("entities"), Key::Name(k), ..] => {
            let Ok(id) = k.parse::<u32>() else {
                return Ok(None);
            };
            if id.to_string() != *k {
                return Ok(None);
            }
            state
                .global_info()
                .entities
                .get(&id)
                .ok_or(Stop::Missing)
                .and_then(|value| value.serialize(query(3)))
        }
        _ => state.serialize(query(0)),
    };
    match result {
        Ok(v) | Err(Stop::Found(v)) => Ok(Some(v)),
        Err(Stop::Missing) => Ok(None),
        Err(Stop::Error(e)) => Err(e),
    }
}

#[derive(Debug)]
enum Stop<T> {
    Found(T),
    Missing,
    Error(String),
}
impl<T: fmt::Debug> fmt::Display for Stop<T> {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{self:?}")
    }
}
impl<T: fmt::Debug> std::error::Error for Stop<T> {}
impl<T: fmt::Debug> ser::Error for Stop<T> {
    fn custom<M: fmt::Display>(msg: M) -> Self {
        Self::Error(msg.to_string())
    }
}

type Selected<T> = Result<T, Stop<T>>;

#[derive(Clone, Copy)]
struct Query<'a, O> {
    output: O,
    path: &'a [Key<'a>],
    shallow: bool,
}

struct Container<'a, O: Output> {
    q: Query<'a, O>,
    items: Option<O::Item>,
    index: usize,
    key: Option<String>,
}
impl<'a, O: Output> Query<'a, O> {
    fn scalar(self, value: Scalar, kind: &'static str) -> Selected<O::Item> {
        if !self.path.is_empty() {
            return Err(Stop::Missing);
        }
        Ok(self.output.scalar(value, kind))
    }

    fn container(self, map: bool) -> Result<Container<'a, O>, Stop<O::Item>> {
        let items = if self.path.is_empty() {
            let output = self.output.container(map);
            if self.shallow {
                return Err(Stop::Found(output));
            }
            Some(output)
        } else {
            None
        };
        Ok(Container {
            q: self,
            items,
            index: 0,
            key: None,
        })
    }
}

impl<O: Output> Container<'_, O> {
    fn push<T: Serialize + ?Sized>(&mut self, key: Key, value: &T) -> Result<(), Stop<O::Item>> {
        if let Some(items) = &mut self.items {
            let item = value.serialize(self.q)?;
            self.q
                .output
                .insert(items, key, item)
                .map_err(Stop::Error)?;
        } else if let Some((first, rest)) = self.q.path.split_first() {
            if *first == key {
                return Err(Stop::Found(value.serialize(Query {
                    path: rest,
                    ..self.q
                })?));
            }
        }
        Ok(())
    }
    fn finish(self) -> Selected<O::Item> {
        self.items.ok_or(Stop::Missing)
    }
}

macro_rules! scalars {
    ($variant:ident, $($method:ident: $t:ty),*) => {$(
        fn $method(self, v: $t) -> Selected<O::Item> {
            self.scalar(Scalar::$variant(v.into()), stringify!($t))
        }
    )*};
}
impl<'a, O: Output> Serializer for Query<'a, O> {
    type Ok = O::Item;
    type Error = Stop<O::Item>;
    type SerializeSeq = Container<'a, O>;
    type SerializeMap = Container<'a, O>;
    type SerializeStruct = Container<'a, O>;
    type SerializeTuple = Container<'a, O>;
    type SerializeTupleStruct = Container<'a, O>;
    type SerializeTupleVariant = Impossible<O::Item, Self::Error>;
    type SerializeStructVariant = Impossible<O::Item, Self::Error>;
    scalars!(Unsigned, serialize_u8:u8,serialize_u16:u16,serialize_u32:u32,serialize_u64:u64,serialize_u128:u128);
    scalars!(Signed, serialize_i8:i8,serialize_i16:i16,serialize_i32:i32,serialize_i64:i64,serialize_i128:i128);
    scalars!(Float, serialize_f32:f32,serialize_f64:f64);
    scalars!(Bool, serialize_bool:bool);
    scalars!(Text, serialize_str:&str);
    fn serialize_char(self, c: char) -> Selected<O::Item> {
        self.serialize_str(c.encode_utf8(&mut [0; 4]))
    }
    fn serialize_bytes(self, v: &[u8]) -> Selected<O::Item> {
        self.collect_seq(v)
    }
    fn serialize_unit(self) -> Selected<O::Item> {
        self.scalar(Scalar::Null, "null")
    }
    fn serialize_none(self) -> Selected<O::Item> {
        self.serialize_unit()
    }
    fn serialize_unit_struct(self, _: &'static str) -> Selected<O::Item> {
        self.serialize_unit()
    }
    fn serialize_unit_variant(self, _: &'static str, _: u32, v: &'static str) -> Selected<O::Item> {
        self.serialize_str(v)
    }
    fn serialize_some<T: Serialize + ?Sized>(self, v: &T) -> Selected<O::Item> {
        if self.shallow && self.path.is_empty() {
            // Optional values retain the right to be cleared even while populated.
            let shape = match v.serialize(self) {
                Ok(shape) | Err(Stop::Found(shape)) => shape,
                Err(e) => return Err(e),
            };
            return Ok(self.output.optional(shape));
        }
        v.serialize(self)
    }
    fn serialize_newtype_struct<T: Serialize + ?Sized>(
        self,
        _: &'static str,
        v: &T,
    ) -> Selected<O::Item> {
        v.serialize(self)
    }
    fn serialize_seq(self, _: Option<usize>) -> Result<Self::SerializeSeq, Self::Error> {
        self.container(false)
    }
    fn serialize_tuple(self, _: usize) -> Result<Self::SerializeTuple, Self::Error> {
        self.container(false)
    }
    fn serialize_tuple_struct(
        self,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeTupleStruct, Self::Error> {
        self.container(false)
    }
    fn serialize_map(self, _: Option<usize>) -> Result<Self::SerializeMap, Self::Error> {
        self.container(true)
    }
    fn serialize_struct(
        self,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeStruct, Self::Error> {
        self.container(true)
    }
    // v9 的枚举只含无载荷的名称。
    fn serialize_newtype_variant<T: Serialize + ?Sized>(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: &T,
    ) -> Selected<O::Item> {
        Err(Stop::Missing)
    }
    fn serialize_tuple_variant(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeTupleVariant, Self::Error> {
        Err(Stop::Missing)
    }
    fn serialize_struct_variant(
        self,
        _: &'static str,
        _: u32,
        _: &'static str,
        _: usize,
    ) -> Result<Self::SerializeStructVariant, Self::Error> {
        Err(Stop::Missing)
    }
}

macro_rules! sequence {
    ($kind:ident,$method:ident) => {
        impl<O: Output> ser::$kind for Container<'_, O> {
            type Ok = O::Item;
            type Error = Stop<O::Item>;
            fn $method<T: Serialize + ?Sized>(&mut self, v: &T) -> Result<(), Self::Error> {
                self.index += 1;
                self.push(Key::Index(self.index - 1), v)
            }
            fn end(self) -> Selected<O::Item> {
                self.finish()
            }
        }
    };
}
sequence!(SerializeSeq, serialize_element);
sequence!(SerializeTuple, serialize_element);
sequence!(SerializeTupleStruct, serialize_field);

impl<O: Output> ser::SerializeStruct for Container<'_, O> {
    type Ok = O::Item;
    type Error = Stop<O::Item>;
    fn serialize_field<T: Serialize + ?Sized>(
        &mut self,
        k: &'static str,
        v: &T,
    ) -> Result<(), Self::Error> {
        self.push(Key::Name(k), v)
    }
    fn end(self) -> Selected<O::Item> {
        self.finish()
    }
}
impl<O: Output> ser::SerializeMap for Container<'_, O> {
    type Ok = O::Item;
    type Error = Stop<O::Item>;
    fn serialize_key<T: Serialize + ?Sized>(&mut self, k: &T) -> Result<(), Self::Error> {
        // v9 对象键只能是字符串或整数，统一为状态路径中的字符串。
        self.key = Some(
            match serde_json::to_value(k).map_err(<Self::Error as ser::Error>::custom)? {
                serde_json::Value::String(s) => s,
                serde_json::Value::Number(n) => n.to_string(),
                _ => return Err(Stop::Missing),
            },
        );
        Ok(())
    }
    fn serialize_value<T: Serialize + ?Sized>(&mut self, v: &T) -> Result<(), Self::Error> {
        let key = self.key.take().ok_or(Stop::Missing)?;
        self.push(Key::Name(&key), v)
    }
    fn end(self) -> Selected<O::Item> {
        self.finish()
    }
}
