"""Scripted HITL answers used by scripts/run_sample.py must match the question asked."""
import pytest

from scripts.run_sample import answer_for


@pytest.mark.parametrize("question,expected", [
    ("What specific type of engineering role are you looking for, such as Software, Civil, Mechanical, or Electrical?", "Software"),
    ("Would you like to search across all of Texas or focus on a particular city or metro area like Austin, Houston, or Dallas?", "Austin"),
    ("What is the primary programming language or stack for this Backend role, such as Python, Java, Node.js, or Go?", "Python"),
    ("What software specialization are you hiring for, such as Full Stack, Frontend, Backend, or DevOps?", "Backend"),
    ("What seniority level are you hiring for?", "Mid-level"),
])
def test_answer_for_matches_question(question, expected):
    assert answer_for(question) == expected
