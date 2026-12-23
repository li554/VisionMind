# SPDX-License-Identifier: MIT
"""把 markdown 正文拆成 QML 能直接渲染的块列表。

QML 的 Text 只认 HTML 的一小撮行内标签（QTextDocument 子集），表格与代码块
必须自己排版，所以这里不做"整段 HTML 丢给 Text"，而是先解析成块：

    {'type': 'p',    'html': '...'}                     段落
    {'type': 'h',    'level': 1, 'html': '...'}         标题
    {'type': 'code', 'lang': 'python', 'text': '...'}   代码块（原样文本）
    {'type': 'list', 'ordered': bool, 'items': [html]}  列表（每项一段行内 HTML）
    {'type': 'table','head': [html], 'rows': [[html]]}  表格（每格一段行内 HTML）
    {'type': 'quote','html': '...'}                     引用
    {'type': 'hr'}                                      分隔线

行内只放行 b/i/code/a/br，其余标签剥掉但保留文字——模型输出里的 script、
style、img 一律丢弃，避免 QML Text 去解释它们。
"""

import html as _html
from functools import lru_cache

import markdown as _md

_BLOCK_TAGS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'ul', 'ol',
               'table', 'blockquote', 'hr'}
_VOID_TAGS = {'br', 'hr', 'img', 'hr', 'input', 'link', 'meta'}
_INLINE_MAP = {'b': 'b', 'strong': 'b', 'i': 'i', 'em': 'i',
               'code': 'code', 'a': 'a', 'br': 'br', 'del': 's', 's': 's'}


class _Node(object):
    __slots__ = ('tag', 'attrs', 'children', 'parent')

    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.children = []
        self.parent = parent

    def text(self):
        out = []
        for child in self.children:
            if isinstance(child, str):
                out.append(child)
            else:
                out.append(child.text())
        return ''.join(out)

    def find_all(self, tag):
        found = []
        for child in self.children:
            if isinstance(child, str):
                continue
            if child.tag == tag:
                found.append(child)
            else:
                found.extend(child.find_all(tag))
        return found


class _DomParser(object):
    """极简 DOM：只保留树结构，属性取 name/value。"""

    def __init__(self):
        from html.parser import HTMLParser

        parser = self

        class _Parser(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.root = _Node('#root')
                self.stack = [self.root]

            def handle_starttag(self, tag, attrs):
                node = _Node(tag, attrs, self.stack[-1])
                self.stack[-1].children.append(node)
                if tag not in _VOID_TAGS:
                    self.stack.append(node)

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)
                if tag not in _VOID_TAGS and self.stack[-1].tag == tag:
                    self.stack.pop()

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, 0, -1):
                    if self.stack[i].tag == tag:
                        del self.stack[i:]
                        return

            def handle_data(self, data):
                if data:
                    self.stack[-1].children.append(data)

        self._parser = _Parser()
        self.root = self._parser.root

    def feed(self, source):
        self._parser.feed(source)
        self._parser.close()
        return self.root


def _inline(node):
    """子树压成一行行内 HTML（白名单标签 + 转义文本）。"""
    out = []

    def walk(item):
        for child in item.children:
            if isinstance(child, str):
                out.append(_html.escape(child, quote=False))
                continue
            tag = child.tag
            if tag in ('script', 'style'):
                continue
            mapped = _INLINE_MAP.get(tag)
            if mapped == 'br':
                out.append('<br/>')
                continue
            if mapped == 'a':
                href = (child.attrs.get('href') or '').strip()
                body = _inline(child)
                if href.startswith(('http://', 'https://', '#')):
                    out.append('<a href="%s">%s</a>'
                               % (_html.escape(href, quote=True), body))
                else:
                    out.append(body)
                continue
            if mapped == 'code':
                # QML 的 StyledText 不认 <code>，用等宽字体 span 代替，保证内容不丢
                out.append('<span style="font-family:Consolas">%s</span>'
                           % _inline(child))
                continue
            if mapped:
                out.append('<%s>%s</%s>' % (mapped, _inline(child), mapped))
                continue
            walk(child)

    walk(node)
    return ''.join(out).strip()


def _pre_lang(node):
    for code in node.find_all('code'):
        cls = code.attrs.get('class') or ''
        for token in cls.split():
            if token.startswith('language-'):
                return token[len('language-'):]
    return ''


def _table(node):
    head = []
    rows = []
    for section in node.children:
        if isinstance(section, str):
            continue
        if section.tag == 'thead':
            for tr in section.find_all('tr'):
                cells = [c for c in tr.children
                         if not isinstance(c, str) and c.tag in ('th', 'td')]
                if cells:
                    head = [_inline(c) for c in cells]
        elif section.tag == 'tbody':
            for tr in section.find_all('tr'):
                cells = [c for c in tr.children
                         if not isinstance(c, str) and c.tag in ('th', 'td')]
                if cells:
                    rows.append([_inline(c) for c in cells])
        elif section.tag == 'tr':
            cells = [c for c in section.children
                     if not isinstance(c, str) and c.tag in ('th', 'td')]
            if cells:
                rows.append([_inline(c) for c in cells])
    if not head and rows:
        head, rows = rows[0], rows[1:]
    return {'type': 'table', 'head': head, 'rows': rows}


def _collect(node, blocks):
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                blocks.append({'type': 'p',
                               'html': _html.escape(child.strip(), quote=False)})
            continue
        tag = child.tag
        if tag == 'p':
            body = _inline(child)
            if body:
                blocks.append({'type': 'p', 'html': body})
        elif tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            blocks.append({'type': 'h', 'level': int(tag[1]), 'html': _inline(child)})
        elif tag == 'pre':
            blocks.append({'type': 'code', 'lang': _pre_lang(child),
                           'text': child.text().rstrip('\n')})
        elif tag in ('ul', 'ol'):
            items = [_inline(li) for li in child.children
                     if not isinstance(li, str) and li.tag == 'li']
            if items:
                blocks.append({'type': 'list', 'ordered': tag == 'ol', 'items': items})
        elif tag == 'table':
            blocks.append(_table(child))
        elif tag == 'blockquote':
            body = _inline(child)
            if body:
                blocks.append({'type': 'quote', 'html': body})
        elif tag == 'hr':
            blocks.append({'type': 'hr'})
        elif tag in ('div', 'section', 'article'):
            _collect(child, blocks)
        elif tag in ('script', 'style'):
            continue
        else:
            body = _inline(child)
            if body:
                blocks.append({'type': 'p', 'html': body})


def _to_html(text):
    return _md.markdown(
        text or '',
        extensions=['fenced_code', 'tables', 'sane_lists', 'nl2br'],
        output_format='html',
    )


@lru_cache(maxsize=32)
def _render_cached(text):
    parser = _DomParser()
    root = parser.feed(_to_html(text))
    blocks = []
    _collect(root, blocks)
    return tuple(_freeze(blocks))


def _freeze(blocks):
    frozen = []
    for block in blocks:
        item = dict(block)
        if item['type'] == 'list':
            item['items'] = tuple(item['items'])
        elif item['type'] == 'table':
            item['head'] = tuple(item['head'])
            item['rows'] = tuple(tuple(row) for row in item['rows'])
        frozen.append(item)
    return frozen


def render_markdown(text):
    """markdown 文本 -> 块列表（每块是普通 dict，可直接给 QML）。"""
    blocks = []
    for block in _render_cached(text or ''):
        item = dict(block)
        if item.get('type') == 'list':
            item['items'] = list(item.get('items') or ())
        elif item.get('type') == 'table':
            item['head'] = list(item.get('head') or ())
            item['rows'] = [list(row) for row in item.get('rows') or ()]
        blocks.append(item)
    return blocks


def to_plain(blocks):
    """块列表 -> 纯文本（日志/摘要用）。"""
    out = []
    for block in blocks:
        kind = block.get('type')
        if kind in ('p', 'h', 'quote'):
            out.append(block.get('html', ''))
        elif kind == 'code':
            out.append(block.get('text', ''))
        elif kind == 'list':
            out.extend(block.get('items') or [])
        elif kind == 'table':
            out.extend(block.get('head') or [])
            for row in block.get('rows') or []:
                out.extend(row)
    return '\n'.join(out)
