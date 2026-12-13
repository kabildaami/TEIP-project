import unittest

from backend.analysis.table_layout import infer_spatial_grid


def token(text, x, y, width, height=10):
    return {
        "text": text,
        "left": x,
        "top": y,
        "width": width,
        "height": height,
        "conf": 95,
    }


class SpatialGridTests(unittest.TestCase):
    def test_near_words_join_and_wide_gaps_form_cells(self):
        layout = infer_spatial_grid(
            [
                token("Ahmed", 10, 10, 40),
                token("Ben", 54, 10, 25),  # 4 px gap: same cell
                token("56", 150, 10, 18),  # wide gap: next cell
                token("2024", 250, 10, 35),  # wide gap: next cell
            ]
        )
        self.assertEqual(layout["column_count"], 3)
        self.assertEqual(layout["grid_rows"][0]["cells"], ["Ahmed Ben", "56", "2024"])

    def test_maximum_column_count_is_fixed_and_wrap_merges_by_alignment(self):
        layout = infer_spatial_grid(
            [
                token("kkkkk", 20, 10, 45),
                token("ahmed", 180, 10, 48),
                token("56", 360, 10, 18),
                token("rami", 180, 22, 40),
                token("nnn", 20, 40, 30),
                token("selma", 180, 40, 42),
                token("23", 360, 40, 18),
            ]
        )
        self.assertEqual(layout["column_count"], 3)
        self.assertEqual(
            [row["cells"] for row in layout["grid_rows"]],
            [["kkkkk", "ahmed rami", "56"], ["nnn", "selma", "23"]],
        )
        self.assertEqual(layout["grid_rows"][0]["visual_lines"], [1, 2])


if __name__ == "__main__":
    unittest.main()
