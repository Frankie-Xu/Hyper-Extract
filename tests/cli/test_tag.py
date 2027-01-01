"""CLI coverage for `he tag` on types with and without a source ledger."""

import json
from pathlib import Path
from unittest.mock import patch

from ontomem.merger import MergeStrategy
from pydantic import BaseModel
from typer.testing import CliRunner, Result

from hyperextract.cli.cli import app
from hyperextract.types import AutoGraph, AutoList, AutoModel
from tests.mocks import MockChatModel, MockEmbeddings

TagKA = AutoList | AutoModel | AutoGraph

runner = CliRunner()


class _ListItem(BaseModel):
    item: str
    type: str = ""
    description: str = ""


class _ModelRecord(BaseModel):
    name: str = ""


class _Node(BaseModel):
    name: str
    type: str = "ENTITY"
    description: str = ""


class _Edge(BaseModel):
    source: str
    target: str
    relation_type: str
    description: str = ""


def _clients() -> tuple[MockChatModel, MockEmbeddings]:
    return MockChatModel(), MockEmbeddings()


def _dump_list_ka(tmp_path: Path) -> tuple[Path, AutoList]:
    llm, embedder = _clients()
    ka = AutoList(item_schema=_ListItem, llm_client=llm, embedder=embedder)
    ka.metadata["template"] = "general/list"
    ka.metadata["lang"] = "en"
    ka_dir = tmp_path / "list-ka"
    ka.dump(ka_dir)
    return ka_dir, ka


def _dump_model_ka(tmp_path: Path) -> tuple[Path, AutoModel]:
    llm, embedder = _clients()
    ka = AutoModel(
        data_schema=_ModelRecord,
        llm_client=llm,
        embedder=embedder,
        strategy_or_merger=MergeStrategy.MERGE_FIELD,
    )
    ka._set_data_state(_ModelRecord(name="alpha"))
    ka.metadata["template"] = "general/model"
    ka.metadata["lang"] = "en"
    ka_dir = tmp_path / "model-ka"
    ka.dump(ka_dir)
    return ka_dir, ka


def _dump_graph_ka(tmp_path: Path) -> tuple[Path, AutoGraph]:
    llm, embedder = _clients()
    ka = AutoGraph(
        node_schema=_Node,
        edge_schema=_Edge,
        node_key_extractor=lambda x: x.name,
        edge_key_extractor=lambda x: f"{x.source}-{x.relation_type}-{x.target}",
        nodes_in_edge_extractor=lambda x: (x.source, x.target),
        llm_client=llm,
        embedder=embedder,
        node_strategy_or_merger=MergeStrategy.MERGE_FIELD,
        edge_strategy_or_merger=MergeStrategy.MERGE_FIELD,
    )
    node = {"name": "Alice", "type": "PERSON", "description": ""}
    ka._node_memory.record_source("doc-1", [node])
    ka._edge_memory.record_source("doc-1", [])
    ka.metadata["template"] = "general/graph"
    ka.metadata["lang"] = "en"
    ka_dir = tmp_path / "graph-ka"
    ka.dump(ka_dir)
    return ka_dir, ka


def _invoke_tag(ka_dir: Path, ka: TagKA, args: list[str]) -> Result:
    with patch("hyperextract.cli.cli.Template.create", return_value=ka):
        return runner.invoke(app, ["tag", str(ka_dir), *args])


def test_tag_add_on_autolist_reports_missing_ledger(tmp_path):
    ka_dir, ka = _dump_list_ka(tmp_path)
    assert not hasattr(ka, "tag_source")

    result = _invoke_tag(ka_dir, ka, ["--source", "doc-1", "--add", "legal"])

    assert result.exit_code == 1, result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "AutoList" in result.output
    assert "source ledger" in result.output
    assert "AttributeError" not in result.output
    assert "Traceback" not in result.output


def test_tag_list_on_autolist_reports_missing_ledger(tmp_path):
    ka_dir, ka = _dump_list_ka(tmp_path)
    assert not hasattr(ka, "sources")

    result = _invoke_tag(ka_dir, ka, ["--source", "doc-1", "--list"])

    assert result.exit_code == 1, result.output
    assert "AutoList" in result.output
    assert "source ledger" in result.output
    assert "AttributeError" not in result.output


def test_tag_list_on_automodel_reports_missing_ledger(tmp_path):
    ka_dir, ka = _dump_model_ka(tmp_path)
    assert not hasattr(ka, "sources")
    assert not hasattr(ka, "tag_source")

    result = _invoke_tag(ka_dir, ka, ["--source", "doc-1", "--list"])

    assert result.exit_code == 1, result.output
    assert "AutoModel" in result.output
    assert "source ledger" in result.output
    assert "AttributeError" not in result.output


def test_tag_show_on_autolist_reports_missing_ledger(tmp_path):
    ka_dir, ka = _dump_list_ka(tmp_path)
    assert not hasattr(ka, "source_tags")

    result = _invoke_tag(ka_dir, ka, ["--source", "doc-1"])

    assert result.exit_code == 1, result.output
    assert "AutoList" in result.output
    assert "source ledger" in result.output
    assert "AttributeError" not in result.output


def test_tag_add_and_list_still_work_on_graph(tmp_path):
    ka_dir, ka = _dump_graph_ka(tmp_path)
    assert hasattr(ka, "tag_source")

    add_result = _invoke_tag(ka_dir, ka, ["--source", "doc-1", "--add", "legal"])
    assert add_result.exit_code == 0, add_result.output
    assert "Tagged!" in add_result.output
    assert "legal" in add_result.output

    reloaded = AutoGraph(
        node_schema=_Node,
        edge_schema=_Edge,
        node_key_extractor=lambda x: x.name,
        edge_key_extractor=lambda x: f"{x.source}-{x.relation_type}-{x.target}",
        nodes_in_edge_extractor=lambda x: (x.source, x.target),
        llm_client=MockChatModel(),
        embedder=MockEmbeddings(),
        node_strategy_or_merger=MergeStrategy.MERGE_FIELD,
        edge_strategy_or_merger=MergeStrategy.MERGE_FIELD,
    )
    reloaded.load(ka_dir)
    assert reloaded.source_tags("doc-1") == ["legal"]

    list_result = _invoke_tag(ka_dir, reloaded, ["--source", "doc-1", "--list"])
    assert list_result.exit_code == 0, list_result.output
    assert "doc-1" in list_result.output
    assert "legal" in list_result.output
    meta = json.loads((ka_dir / "metadata.json").read_text(encoding="utf-8"))
    assert meta["template"] == "general/graph"
