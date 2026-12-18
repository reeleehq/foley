# foley.sources.pronunciation

The one rule that tells a person saying a word from a sound effect (#295, #328).

Wikimedia Commons and Openverse (its `wikimedia_audio` provider) both serve Lingua
Libre’s `LL-Q…` recordings and files filed under a *pronunciation* category. Each
adapter reads the same `exclude` config block and asks [`is_pronunciation()`](#foley.sources.pronunciation.is_pronunciation), so
the rule cannot drift between them:

* `pronunciation_title`: a regex searched in the title;
* `pronunciation_category_words`: words, matched (case-insensitively) inside any
  category name.

### Functions

| [`is_pronunciation`](#foley.sources.pronunciation.is_pronunciation)(rule, \*[, title, categories])   | Whether a file with this `title` and these `categories` is a spoken word.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|

### foley.sources.pronunciation.is_pronunciation(rule, `*`, title='', categories=())

Whether a file with this `title` and these `categories` is a spoken word.

* **Parameters:**
  * **rule** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)]) – An adapter’s `exclude` config block (`None` or empty: nothing is).
  * **title** ([`object`](https://docs.python.org/3/builtins/functions.html#object)) – The file’s title (anything; read as text).
  * **categories** ([`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)) – Category names (strings, or `{"title": name}` mappings as
    MediaWiki returns them).
* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

```pycon
>>> rule = {"pronunciation_title": r"^(File:)?LL-Q\d+ ",
...         "pronunciation_category_words": ["pronunciation"]}
>>> is_pronunciation(rule, title="LL-Q1860 (eng)-Nattes-whoosh.wav")
True
>>> is_pronunciation(rule, title="En-us-stumble.ogg",
...                  categories=[{"title": "Category:U.S. English pronunciation"}])
True
>>> is_pronunciation(rule, title="whoosh.wav", categories=["Whooshes"])
False
>>> is_pronunciation(None, title="LL-Q1860 (eng)-x.wav")
False
```
