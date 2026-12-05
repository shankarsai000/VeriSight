#include <json/json.h>

#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace {

bool parse_json_file(const fs::path& file_path, Json::Value& out, std::string& err) {
    std::ifstream in(file_path, std::ios::binary);
    if (!in) {
        err = "unable to open file: " + file_path.string();
        return false;
    }

    Json::CharReaderBuilder builder;
    builder["strictRoot"] = true;
    builder["rejectDupKeys"] = true;

    JSONCPP_STRING errs;
    if (!Json::parseFromStream(builder, in, &out, &errs)) {
        err = "jsoncpp parse error in " + file_path.string() + ": " + errs;
        return false;
    }
    return true;
}

bool check_polygon_norm(const Json::Value& poly, const std::string& label, std::vector<std::string>& problems) {
    if (!poly.isArray() || poly.size() < 3) {
        problems.push_back(label + ": target_polygon_norm must be an array with >= 3 vertices");
        return false;
    }
    for (Json::ArrayIndex i = 0; i < poly.size(); ++i) {
        const Json::Value& pt = poly[i];
        if (!pt.isArray() || pt.size() != 2 || !pt[0].isNumeric() || !pt[1].isNumeric()) {
            problems.push_back(label + ": invalid polygon vertex at index " + std::to_string(i));
            return false;
        }
        double x = pt[0].asDouble();
        double y = pt[1].asDouble();
        if (x < 0.0 || x > 1000.0 || y < 0.0 || y > 1000.0) {
            problems.push_back(label + ": polygon vertex out of [0,1000] bounds");
            return false;
        }
    }
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "Usage: verisight_jsoncpp_check <dataset_dir>\n";
        return 2;
    }

    const fs::path dataset_dir(argv[1]);
    const fs::path manifest_path = dataset_dir / "manifest.json";

    std::vector<std::string> problems;
    Json::Value manifest;
    std::string parse_err;

    if (!parse_json_file(manifest_path, manifest, parse_err)) {
        problems.push_back(parse_err);
    }

    int n_pairs = 0;
    int n_tasks = 0;

    if (problems.empty()) {
        if (!manifest.isObject()) {
            problems.push_back("manifest.json: root must be a JSON object");
        } else {
            if (!manifest["n_pairs"].isInt()) {
                problems.push_back("manifest.json: n_pairs must be an integer");
            } else {
                n_pairs = manifest["n_pairs"].asInt();
            }

            if (!manifest["n_tasks"].isInt() || manifest["n_tasks"].asInt() != 2 * n_pairs) {
                problems.push_back("manifest.json: n_tasks must equal 2 * n_pairs");
            } else {
                n_tasks = manifest["n_tasks"].asInt();
            }

            if (!manifest["merkle_root"].isString() || manifest["merkle_root"].asString().size() != 64) {
                problems.push_back("manifest.json: merkle_root must be a 64-char hex string");
            }

            const Json::Value& pairs = manifest["pairs"];
            if (!pairs.isArray() || static_cast<int>(pairs.size()) != n_pairs) {
                problems.push_back("manifest.json: pairs array length must match n_pairs");
            } else {
                for (Json::ArrayIndex i = 0; i < pairs.size(); ++i) {
                    const Json::Value& entry = pairs[i];
                    const std::string pair_id = entry["pair_id"].asString();
                    const fs::path pair_file = dataset_dir / entry["file"].asString();

                    Json::Value pair_doc;
                    if (!parse_json_file(pair_file, pair_doc, parse_err)) {
                        problems.push_back(parse_err);
                        continue;
                    }

                    if (!pair_doc["edit_distance"].isInt() || pair_doc["edit_distance"].asInt() != 1) {
                        problems.push_back(pair_id + ": edit_distance must be 1");
                    }

                    const Json::Value& orig = pair_doc["original"];
                    const Json::Value& cf = pair_doc["counterfactual"];
                    if (!orig.isObject() || !cf.isObject()) {
                        problems.push_back(pair_id + ": original and counterfactual must be JSON objects");
                        continue;
                    }

                    const Json::Value& oq = orig["question"];
                    const Json::Value& cq = cf["question"];
                    if (!oq.isObject() || !cq.isObject()) {
                        problems.push_back(pair_id + ": missing question objects");
                        continue;
                    }

                    if (oq["prompt_text"].asString() != cq["prompt_text"].asString()) {
                        problems.push_back(pair_id + ": prompt_text mismatch between twins");
                    }
                    if (oq["expected_answer"].asString() == cq["expected_answer"].asString()) {
                        problems.push_back(pair_id + ": expected_answer must differ between twins");
                    }

                    if (!orig["audit_receipt"]["passed"].asBool()) {
                        problems.push_back(pair_id + ": original audit_receipt.passed must be true");
                    }
                    if (!cf["audit_receipt"]["passed"].asBool()) {
                        problems.push_back(pair_id + ": counterfactual audit_receipt.passed must be true");
                    }

                    check_polygon_norm(oq["target_polygon_norm"], pair_id + ".o", problems);
                    check_polygon_norm(cq["target_polygon_norm"], pair_id + ".c", problems);
                }
            }
        }
    }

    Json::Value report(Json::objectValue);
    report["ok"] = problems.empty();
    report["parser"] = "open-source-parsers/jsoncpp";
    report["n_pairs"] = n_pairs;
    report["n_tasks"] = n_tasks;

    Json::Value probs(Json::arrayValue);
    for (const auto& p : problems) {
        probs.append(p);
    }
    report["problems"] = probs;

    Json::StreamWriterBuilder writer;
    writer["indentation"] = "  ";
    std::cout << Json::writeString(writer, report) << "\n";

    return problems.empty() ? 0 : 1;
}
