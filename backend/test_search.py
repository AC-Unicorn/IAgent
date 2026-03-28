"""Quick test to verify the web search tool returns usable results."""

from main import run_web_search


def test_web_search():
    query = "Python programming language"
    result = run_web_search(query)

    print(f"Query: {query}\n")
    print(f"Result:\n{result}\n")

    assert result, "Result should not be empty"
    assert result != "No results found.", "Expected actual results"
    assert "Source:" in result, "Result should contain source URLs"
    print("PASSED")


if __name__ == "__main__":
    test_web_search()
