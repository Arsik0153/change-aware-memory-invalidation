from unittest.mock import Mock

import pytest

from integrations.opencode import selective_context as context


@pytest.fixture
def rank(repo, tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'index'))

    def select(source, task):
        (repo.root / 'unit.py').write_text(source)
        result = context.select_source(repo.root, task, tmp_path / 'state')
        return dict(result['audit']['ranking'])

    return select


def test_absent_names_skip_searches_but_keep_quoted_terms_and_path_scores(rank, monkeypatch):
    monkeypatch.setattr(context, 're', Mock(wraps=context.re))
    scores = rank('def Straße(): pass\ndef spare(): pass\n', 'Read `STRASSE` in unit.py')
    assert scores == {'unit.py:Straße': 69, 'unit.py:spare': 36}
    context.re.search.assert_not_called()


def test_name_bonus_still_requires_exact_quotes_prefixes_or_word_boundaries(rank):
    source = ('class Box:\n    def go(self): pass\n'
              'class Other:\n    def go(self): pass\n'
              'def a(): pass\ndef café(): pass\ndef parse(): pass\n')
    scores = rank(source, 'Read `Box.go`, function a, (café), and parse_more')
    assert scores['unit.py:Box.go'] == 61
    assert scores['unit.py:Other.go'] == 9
    assert scores['unit.py:a'] == 20
    assert scores['unit.py:café'] == 29
    assert scores['unit.py:parse'] == 9
