from text import caesar, is_palindrome, slugify, truncate, word_count


def test_slugify():
    assert slugify("Hello World") == "hello-world"
    assert slugify("a  --  b") == "a-b"
    assert slugify("  Hi! ") == "hi"


def test_word_count():
    assert word_count("one two three") == 3
    assert word_count("  one   two ") == 2
    assert word_count("") == 0


def test_truncate():
    assert truncate("hello world", 8) == "hello..."
    assert truncate("abc", 3) == "abc"
    assert truncate("ab", 5) == "ab"


def test_palindrome():
    assert is_palindrome("A man, a plan, a canal: Panama")
    assert is_palindrome("12321")
    assert not is_palindrome("1a2")


def test_caesar():
    assert caesar("abc", 1) == "bcd"
    assert caesar("xyz", 3) == "abc"
    assert caesar("Hello, World!", 13) == "Uryyb, Jbeyq!"
