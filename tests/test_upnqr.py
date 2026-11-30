import datetime
import re
from decimal import Decimal

import pytest
from pydantic import ValidationError

import upnqr


def make_data(znesek=Decimal('19.99'), **overrides):
    fields = dict(
        placnik=upnqr.Placnik(ime='Placnik d.o.o.', ulica='Ulica 1', kraj='1000 Ljubljana'),
        prejemnik=upnqr.Prejemnik(
            ime='Prejemnik d.o.o.',
            ulica='Cesta 2',
            kraj='2000 Maribor',
            iban='SI56020100012345678',
        ),
        znesek=znesek,
        koda_namena='OTHR',
        namen_placila='Racun 2026-0001',
        rok_placila=datetime.date(2026, 11, 6),
        referenca='SI00123456',
    )
    fields.update(overrides)
    return upnqr.Data(**fields)


def amount_field(data):
    return upnqr.upn_string(data).split('\n')[8]


def test_upn_string_matches_the_specification_layout():
    assert upnqr.upn_string(make_data()) == '\n'.join([
        'UPNQR',
        '',
        '',
        '',
        '',
        'Placnik d.o.o.',
        'Ulica 1',
        '1000 Ljubljana',
        '00000001999',
        '',
        '',
        'OTHR',
        'Racun 2026-0001',
        '06.11.2026',
        'SI56020100012345678',
        'SI00123456',
        'Prejemnik d.o.o.',
        'Cesta 2',
        '2000 Maribor',
        '163',
        '',
    ])


@pytest.mark.parametrize('znesek, expected', [
    (Decimal('19.99'), '00000001999'),
    (Decimal('0.29'), '00000000029'),
    (Decimal('4.35'), '00000000435'),
    (Decimal('1.15'), '00000000115'),
    (Decimal('123.45'), '00000012345'),
    (Decimal('0'), '00000000000'),
    (Decimal('999999999.99'), '99999999999'),
])
def test_amount_is_encoded_in_exact_cents(znesek, expected):
    assert amount_field(make_data(znesek)) == expected


@pytest.mark.parametrize('znesek, expected', [
    (19.99, '00000001999'),
    (0.29, '00000000029'),
    (42, '00000004200'),
    ('4.35', '00000000435'),
])
def test_float_int_and_string_amounts_are_encoded_in_exact_cents(znesek, expected):
    assert amount_field(make_data(znesek)) == expected


@pytest.mark.parametrize('znesek', [Decimal('-0.01'), Decimal('1000000000')])
def test_invalid_amount_is_rejected(znesek):
    with pytest.raises(ValidationError):
        make_data(znesek)


def test_reference_may_contain_hyphens():
    data = make_data(referenca='SI12123-456-78')

    assert upnqr.upn_string(data).split('\n')[15] == 'SI12123-456-78'


@pytest.mark.parametrize('overrides', [
    {'referenca': 'XX'},
    {'koda_namena': 'othr'},
    {'namen_placila': 'A' * 43},
])
def test_invalid_payment_fields_are_rejected(overrides):
    with pytest.raises(ValidationError):
        make_data(**overrides)


@pytest.mark.parametrize('iban', ['SI56 0201 0001 2345 678', 'SI5602010001234567'])
def test_invalid_iban_is_rejected(iban):
    with pytest.raises(ValidationError):
        upnqr.Prejemnik(ime='Prejemnik', ulica='Cesta 2', kraj='2000 Maribor', iban=iban)


@pytest.mark.parametrize('ime', [
    'A' * 34,
    'Line\nbreak d.o.o.',
    'Line\rbreak d.o.o.',
    'Quote ’ d.o.o.',
    'Emoji \U0001f600',
])
def test_unsafe_person_text_is_rejected(ime):
    with pytest.raises(ValidationError):
        upnqr.Placnik(ime=ime, ulica='Ulica 1', kraj='1000 Ljubljana')


def test_unsafe_purpose_is_rejected():
    with pytest.raises(ValidationError):
        make_data(namen_placila='Racun\n2026-0001')


@pytest.mark.parametrize('value, expected', [
    ('Kavarna ’Pri Lojzetu’ d.o.o.', "Kavarna 'Pri Lojzetu' d.o.o."),
    ('Gradnje – Novak s.p.', 'Gradnje - Novak s.p.'),
    ('Crème brûlée', 'Creme brulée'),
    ('Škofja Loka', 'Škofja Loka'),
    ('Ulica 1\nKlet', 'Ulica 1 Klet'),
    ('  Ulica   1  ', 'Ulica 1'),
    ('Emoji \U0001f600 d.o.o.', 'Emoji ? d.o.o.'),
    (None, ''),
])
def test_clean_text_is_encodable_on_one_line(value, expected):
    assert upnqr.clean_text(value, 33) == expected


def test_clean_text_cuts_to_max_length():
    assert upnqr.clean_text('A' * 40, 33) == 'A' * 33


def test_cleaned_text_produces_qr_with_fields_in_place():
    placnik = upnqr.Placnik(
        ime=upnqr.clean_text('Kavarna ’Pri Lojzetu’ – Crème', 33),
        ulica=upnqr.clean_text('Ulica 1\nKlet', 33),
        kraj='1000 Ljubljana',
    )
    data = make_data(placnik=placnik)

    fields = upnqr.upn_string(data).split('\n')

    assert fields[6] == 'Ulica 1 Klet'
    assert fields[7] == '1000 Ljubljana'
    assert upnqr.make_from_data(data).get_size() == 77


def test_slovene_characters_are_encoded_in_iso_8859_2():
    placnik = upnqr.Placnik(ime='Ščž d.o.o.', ulica='Ulica 1', kraj='1000 Ljubljana')

    qr = upnqr.make_from_data(make_data(placnik=placnik))

    assert qr.get_size() == 77


def test_to_pil_has_one_pixel_per_module_plus_border():
    qr = upnqr.make_from_data(make_data())

    img = upnqr.to_pil(qr, border=4)

    assert img.size == (85, 85)
    assert img.getpixel((0, 0)) == 1
    assert img.getpixel((4, 4)) == 0


def test_to_svg_centres_the_code_inside_the_border():
    qr = upnqr.make_from_data(make_data())

    svg = upnqr.to_svg(qr, border=4)

    xs = [int(x) for x in re.findall(r'M(\d+),', svg)]
    ys = [int(y) for y in re.findall(r'M\d+,(\d+)', svg)]
    assert 'viewBox="0 0 85 85"' in svg
    assert (min(xs), max(xs)) == (4, 80)
    assert (min(ys), max(ys)) == (4, 80)


def test_to_svg_path_scales_the_border():
    qr = upnqr.make_from_data(make_data())

    path = upnqr.to_svg_path(qr, border=1, x0=10, y0=20, s=2)

    # The top-left finder pattern starts at module (0, 0), shifted by one
    # border module of size 2.
    assert path.split(' ')[0] == 'M12,22h2v2h-2z'


def test_to_text_has_one_line_per_module_row():
    qr = upnqr.make_from_data(make_data())

    text = upnqr.to_text(qr, border=1)

    lines = text.split('\n')
    assert len(lines) == 79
    assert all(len(line) == 79 * 2 for line in lines)
