import unittest

from scripts.paper_ids import doi_key, paper_fields, paper_key


class PaperIds(unittest.TestCase):
    def test_doi_normalization_and_presentation_paths(self):
        self.assertEqual(doi_key("10.1234/AbC.(v2)"), "doi:10.1234/abc.(v2)")
        self.assertEqual(doi_key("10.48550/arXiv.2401.12345v2"), "2401.12345")
        self.assertEqual(paper_key("https://doi.org/10.1234/AbC%2Fv2"), "doi:10.1234/abc/v2")
        self.assertEqual(paper_key("https://www.biorxiv.org/content/10.1101/2024.01.01.123456v2.full.pdf"),
                         "doi:10.1101/2024.01.01.123456")
        self.assertEqual(paper_key("https://arxiv.org/pdf/2401.12345v3.pdf"), "2401.12345")
        self.assertIsNone(doi_key("10.1234/a b"))

    def test_strict_host_scheme_and_recognized_paths(self):
        for url in ("http://doi.org/10.1234/a", "https://doi.org.evil.test/10.1234/a",
                    "https://user@doi.org/10.1234/a", "https://doi.org:443/10.1234/a",
                    "https://nature.com/news/a", "https://example.org/doi/10.1234/a",
                    "https://nature.com/articles/opaque-slug"):
            self.assertIsNone(paper_key(url), url)
        self.assertEqual(paper_key("https://www.nature.com/doi/full/10.1038/s41586-024-1234-5"),
                         "doi:10.1038/s41586-024-1234-5")

    def test_field_mapping_is_sorted_and_multilabel(self):
        self.assertEqual(paper_fields(["arxiv:stat.ML", "biorxiv:neuroscience", "medrxiv:medicine",
                                      "eess.SY", "unknown:computing"]),
                         ["biology", "engineering", "math-stat", "medicine"])

    def test_all_arxiv_archives(self):
        expected = {
            "cs.AI": "computing",
            "eess.SY": "engineering",
            "math.CO": "math-stat",
            "stat.ME": "math-stat",
            "astro-ph.CO": "physics",
            "cond-mat.mes-hall": "physics",
            "gr-qc": "physics",
            "hep-ex": "physics",
            "hep-lat": "physics",
            "hep-ph": "physics",
            "hep-th": "physics",
            "math-ph": "physics",
            "nlin.CD": "physics",
            "nucl-ex": "physics",
            "nucl-th": "physics",
            "physics.soc-ph": "physics",
            "quant-ph": "physics",
            "q-bio.NC": "biology",
            "econ.EM": "economics",
            "q-fin.PR": "economics",
        }
        self.assertEqual(len(expected), 20)
        for subject, field in expected.items():
            self.assertEqual(paper_fields([f"arxiv:{subject}"]), [field], subject)

    def test_biorxiv_and_medrxiv_categories(self):
        biorxiv_biology = [
            "Animal Behavior and Cognition", "Biochemistry", "Biophysics",
            "Cancer Biology", "Clinical Trials", "Developmental Biology",
            "Evolutionary Biology", "Paleontology", "Pharmacology and Toxicology",
            "Physiology", "Plant Biology", "Scientific Communication and Education",
            "Synthetic Biology", "Systems Biology", "Zoology",
        ]
        for category in biorxiv_biology:
            self.assertEqual(paper_fields([f"biorxiv:{category}"]), ["biology"], category)
        self.assertEqual(paper_fields(["biorxiv:Pathology"]), ["medicine"])

        medrxiv_medicine = [
            "Addiction Medicine", "Allergy and Immunology", "Anesthesia",
            "Cardiovascular Medicine", "Dentistry and Oral Medicine", "Dermatology",
            "Emergency Medicine", "Endocrinology", "Endocrinology and Metabolism",
            "Forensic Medicine", "Gastroenterology", "Genetic and Genomic Medicine",
            "Geriatric Medicine", "Health Policy",
            "Health Systems and Quality Improvement", "Hematology",
            "HIV-AIDS", "HIV/AIDS", "Intensive Care and Critical Care Medicine",
            "Medical Education", "Medical Ethics", "Nephrology", "Neurology",
            "Nutrition", "Obstetrics and Gynecology",
            "Occupational and Environmental Health", "Ophthalmology", "Orthopedics",
            "Otolaryngology", "Palliative Medicine", "Pediatrics",
            "Pharmacology and Therapeutics", "Primary Care Research",
            "Psychiatry and Clinical Psychology", "Public and Global Health",
            "Radiology and Imaging", "Rehabilitation Medicine and Physical Therapy",
            "Respiratory Medicine", "Rheumatology", "Sexual and Reproductive Health",
            "Sports Medicine", "Toxicology", "Transplantation", "Urology",
        ]
        for category in medrxiv_medicine:
            self.assertEqual(paper_fields([f"medrxiv:{category}"]), ["medicine"], category)

    def test_crossref_asjc_subjects_and_punctuation(self):
        cases = {
            "crossref:Computer Science": "computing",
            "crossref:Artificial Intelligence": "computing",
            "crossref:Software": "computing",
            "crossref:Information Systems": "computing",
            "crossref:Mathematics": "math-stat",
            "crossref:Applied Mathematics": "math-stat",
            "crossref:Statistics": "math-stat",
            "crossref:Statistics and Probability": "math-stat",
            "crossref:Statistics & Probability": "math-stat",
            "crossref:Physics and Astronomy": "physics",
            "crossref:Physics & Astronomy": "physics",
            "crossref:Astronomy and Astrophysics": "physics",
            "crossref:Condensed Matter Physics": "physics",
            "crossref:Nuclear and High Energy Physics": "physics",
            "crossref:General Medicine": "medicine",
            "crossref:Medicine": "medicine",
            "crossref:Immunology and Microbiology": "medicine",
            "crossref:Agricultural and Biological Sciences": "biology",
            "crossref:Biochemistry, Genetics and Molecular Biology": "biology",
            "crossref:Economics, Econometrics and Finance": "economics",
            "crossref:Economics, Econometrics & Finance": "economics",
            "crossref:Economics and Econometrics": "economics",
            "crossref:Electrical and Electronic Engineering": "engineering",
            "crossref:Mechanical Engineering": "engineering",
            "crossref:Biomedical Engineering": "engineering",
        }
        for subject, field in cases.items():
            self.assertEqual(paper_fields([subject]), [field], subject)

    def test_existing_specific_mappings_preserved(self):
        self.assertEqual(paper_fields(["bioinformatics"]), ["biology"])
        self.assertEqual(paper_fields(["bioengineering"]), ["engineering"])
        self.assertEqual(paper_fields(["health-economics"]), ["economics"])
        self.assertEqual(paper_fields(["health-informatics"]), ["medicine"])
        self.assertEqual(paper_fields(["finance"]), ["economics"])


if __name__ == "__main__":
    unittest.main()
