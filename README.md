# Veyra

**Backend Veyry, aplikacji na Androida do symulacji bankowości z obsługą wielu rachunków i walut.**

(To mój autorski projekt banku internetowego inspirowany Revolutem.)

Veyra pozwala zarządzać wirtualnymi środkami w PLN, EUR i USD. Użytkownik może
otwierać i nazywać rachunki, przenosić pieniądze między własnymi rachunkami
oraz wymieniać waluty po kursach referencyjnych Narodowego Banku Polskiego.
Pulpit pokazuje salda, a wspólna historia pozwala wyszukiwać i filtrować
wykonane operacje.

Projekt jest w trakcie rozwoju. W kolejnych wersjach planuję dodać nowe funkcje.

## Funkcje

| Obszar | Możliwości |
| --- | --- |
| Rachunki | Wiele rachunków jednej waluty, własne nazwy i podgląd sald |
| Przeniesienia | Operacje między własnymi rachunkami w tej samej walucie |
| Wymiana walut | Aktualne kursy NBP, wykres historyczny oraz wycena przed zatwierdzeniem |
| Historia operacji | Wspólna lista przeniesień i wymian, wyszukiwanie po opisie lub ID oraz filtry po typie, rachunku, walucie i dacie |
| Dostęp do konta | Rejestracja i logowanie hasłem, odświeżanie sesji oraz opcjonalne logowanie PIN-em na przypisanym urządzeniu |

## Specyfikacja techniczna

| Element | Technologie |
| --- | --- |
| Aplikacja Android | Kotlin, Jetpack Compose, Retrofit, Paging 3 |
| Backend | Python 3.13, FastAPI, Pydantic |
| Baza danych | PostgreSQL, SQLAlchemy, Psycopg, Alembic |
| Uwierzytelnianie | JWT, rotacja refresh tokenów, Argon2id |
| Dane walutowe | Średnie kursy z tabeli A NBP |

Backend zapisuje zmiany sald i odpowiadające im operacje w jednej transakcji.
Ponowienie tego samego potwierdzenia z tym samym kluczem idempotencji
zwraca zapisany wynik bez ponownego obciążenia rachunku.
