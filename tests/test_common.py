from common import looks_italian, problems


def test_italian_is_detected_and_english_is_not():
    assert looks_italian("Le ossa sono formate da tessuto che presenta una struttura complessa e della matrice")
    assert not looks_italian("The bones are made of tissue that has a complex structure and a matrix")


def test_english_non_prefix_is_not_italian():
    assert not looks_italian("Chronic, non-neoplastic, non-infectious disease processes of the tract")


def test_clean_translation_has_no_problems():
    src = "<b>Seno Venoso</b> (5%): Localizza? vicino all&#x27;ingresso della vena cava."
    assert problems(src, "<b>Sinus venosus</b> (5%): Located near the entrance of the vena cava.") == []


def test_changed_numbers_are_caught():
    assert "numbers" in problems("Il tasso a 5 anni è del 60-70%.", "The rate is high.")


def test_digits_inside_words_are_broken_ligatures_not_numbers():
    assert problems("Pneumopa6e infeAve ﬁbrosan6 sono processi cronici", "Fibrosing infectious pneumopathies are chronic") == []


def test_untranslated_and_implausible_length_are_caught():
    src = "Questo tumore presenta una crescita lenta e può recidivare dopo la rimozione chirurgica."
    assert "italian" in problems(src, src)
    assert "length" in problems(src, "Slow.")
