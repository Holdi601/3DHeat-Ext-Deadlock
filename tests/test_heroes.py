"""Heroes by id: names, the figure each is drawn with, names read from an install's own text."""

from heat3d_ext_deadlock import heroes


def test_names_and_figures():
    assert heroes.hero_name(6) == "Abrams"
    assert heroes.hero_code(6) == "hero_atlas"
    assert heroes.figure_name(18) == "deadlock-mo-krill"
    assert heroes.figure_name(None) == ""
    assert heroes.hero_name(999) == "Hero 999"
    assert heroes.slug("The Doorman") == "the-doorman"


def test_every_figure_name_is_unique():
    names = [heroes.figure_name(i) for i in heroes.HEROES]
    assert len(names) == len(set(names))


def test_names_from_install(tmp_path):
    loc = tmp_path / "resource" / "localization" / "citadel_gc_hero_names"
    loc.mkdir(parents=True)
    (loc / "citadel_gc_hero_names_english.txt").write_text(
        '"lang"\n{\n "Language" "english"\n "Tokens"\n {\n  "hero_atlas:n" "Abrams"\n  "hero_newone:n" "New One"\n }\n}\n',
        encoding="utf-8")
    names = heroes.names_from_install(tmp_path)
    assert names.get("hero_newone") == "New One"
